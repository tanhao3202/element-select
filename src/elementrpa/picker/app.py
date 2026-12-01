"""ElementPicker GUI — Tkinter, zero extra dependencies (DESIGN.md §10).

Layout: three toolbar rows (project / library actions / search) · left library tree
· right notebook (detail · YAML source · audit) · bottom status bar.

Scope: browse + search, inspect, structured edit, YAML edit, rename, delete,
verify (highlight + match count), browser grab, export/import, audit, and
remembered window/column state.
"""

from __future__ import annotations

import json
import queue
import re
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any

from playwright.sync_api import Error as PlaywrightError

from elementrpa.core.errors import ContextGone, ElementRPAError
from elementrpa.core.models import Engine, Expect, Kind, ParamSpec, Target
from elementrpa.core.render import (
    placeholders_in,
    render_target,
    slice_to_placeholder,
)
from elementrpa.drivers.browser import DEFAULT_CDP_URL, BrowserDriver
from elementrpa.drivers.extension import ExtensionBrowserDriver, ExtensionHandle
from elementrpa.library.library import ElementLibrary, create_skeleton
from elementrpa.picker.grab import (
    FLAT_TEMPLATE_STD,
    TEMPLATE_DIR,
    append_variant,
    browser_target,
    desktop_target,
    grab_outline,
    group_kind_error,
    image_target,
    suggest_desktop_name,
    suggest_image_name,
    template_contrast,
    template_filename,
)
from elementrpa.picker.highlight import MISS_COLOR, ScreenHighlighter
from elementrpa.picker.screen_pick import pick_rect
from elementrpa.picker.state import PickerState, save_last_project

FONT_UI = ("Microsoft YaHei UI", 9)
FONT_SMALL = ("Consolas", 8)
FONT_MONO = ("Consolas", 9)

KIND_COLORS = {
    Kind.BROWSER: "#1f6feb",
    Kind.DESKTOP: "#1a7f37",
    Kind.IMAGE: "#bc4c00",
}
GROUP_COLOR = "#57606a"
TARGET_COLOR = "#1f2328"

STATUS_COLORS = {
    "idle": "#57606a",
    "ok": "#1a7f37",
    "warn": "#9a6700",
    "error": "#b42318",
}

# How long the page highlight stays visible after a verify action.
HIGHLIGHT_MS = 2000

#: Let the desktop repaint after the overlay is destroyed (框选后的截图时机).
SNAPSHOT_SETTLE_S = 0.08


class ElementPickerApp:
    """Main window of the element picker.

    Args:
        root: Tk root window.
        project_root: Project root containing ``library/`` (defaults to ``cwd``).
        state_path: Where to persist window geometry / column widths. Defaults to
            ``<project>/.cache/picker-ui.json``; pass an explicit path in tests.
    """

    def __init__(
        self,
        root: tk.Tk,
        project_root: Path | None = None,
        state_path: Path | None = None,
    ) -> None:
        self.root = root
        self.project_root = Path(project_root) if project_root else Path.cwd()
        self._state_path = Path(state_path) if state_path else None
        self.state = PickerState.load(self._state_file())
        self.library: ElementLibrary | None = None
        self.current_ref: str | None = None
        self._current_target: Target | None = None
        self._draft_strategies: list[dict[str, Any]] = []
        self._driver: BrowserDriver | ExtensionBrowserDriver | None = None
        self._desktop_driver: Any | None = None
        self._desktop_key: str | None = None
        self.highlighter = ScreenHighlighter(root)
        self._highlight_job: str | None = None
        self._highlighted_locator: Any | None = None
        self._audit_refs: dict[str, str] = {}
        self._suspend_select = False

        root.title("elementSelect — 元素选择器")
        root.geometry(self.state.geometry or "1180x760")
        root.minsize(980, 620)

        self._build_toolbar()
        self._build_body()
        self._build_statusbar()
        self._open_project(self.project_root)
        self.root.after_idle(self._apply_state)

    # ------------------------------------------------------------------ state

    def _state_file(self) -> Path:
        """Resolve the state file: explicit override or ``<project>/.cache``."""
        if self._state_path is not None:
            return self._state_path
        return self.project_root / ".cache" / "picker-ui.json"

    def _apply_state(self) -> None:
        """Restore the sash and column widths once the window is realised."""
        if self.state.sash is not None:
            try:
                self.paned.sashpos(0, self.state.sash)
            except tk.TclError:  # pragma: no cover - not realised yet
                pass
        for cid, width in self.state.columns.items():
            try:
                self.strategy_tree.column(cid, width=width)
            except tk.TclError:  # pragma: no cover - widget destroyed
                pass

    def _capture_state(self) -> PickerState:
        """Read the current window geometry / sash / column widths."""
        geometry = None
        try:
            if self.root.winfo_width() > 400 and self.root.winfo_height() > 300:
                geometry = self.root.winfo_geometry()
        except tk.TclError:  # pragma: no cover - window destroyed
            geometry = None
        sash = None
        try:
            position = self.paned.sashpos(0)
            if position > 0:
                sash = position
        except tk.TclError:  # pragma: no cover - not realised
            sash = None
        columns = dict(self.state.columns)
        for cid in columns:
            try:
                columns[cid] = int(self.strategy_tree.column(cid, "width"))
            except tk.TclError:  # pragma: no cover - widget destroyed
                pass
        return PickerState(geometry=geometry, sash=sash, columns=columns)

    # ---------------------------------------------------------------- building

    def _build_toolbar(self) -> None:
        # Row 1 — project directory (entry stretches, buttons stay right).
        bar = ttk.Frame(self.root, padding=(10, 8, 10, 0))
        bar.pack(side="top", fill="x")

        ttk.Label(bar, text="项目目录:", font=FONT_UI).pack(side="left")
        self.project_var = tk.StringVar(value=str(self.project_root))
        ttk.Entry(bar, textvariable=self.project_var, width=24).pack(
            side="left", padx=(6, 6), fill="x", expand=True
        )
        ttk.Button(bar, text="浏览…", command=self._choose_project).pack(side="left")
        ttk.Button(
            bar,
            text="打开库",
            command=lambda: self._open_project(Path(self.project_var.get())),
        ).pack(side="left", padx=(6, 0))

        # Row 2 — library actions (left) and grab actions (right).
        bar2 = ttk.Frame(self.root, padding=(10, 6, 10, 0))
        bar2.pack(side="top", fill="x")

        ttk.Button(bar2, text="新建分组", command=self._new_group).pack(side="left")
        ttk.Button(bar2, text="刷新", command=self._refresh_all).pack(
            side="left", padx=4
        )
        self._build_library_menu(bar2)

        ttk.Button(bar2, text="抓取: 图片", command=self._grab_image).pack(
            side="right"
        )
        ttk.Button(bar2, text="抓取: 桌面", command=self._grab_desktop).pack(
            side="right", padx=4
        )
        ttk.Button(bar2, text="抓取: 浏览器", command=self._grab_browser).pack(
            side="right"
        )

        # Row 3 — search box + result counter.
        bar3 = ttk.Frame(self.root, padding=(10, 6))
        bar3.pack(side="top", fill="x")

        ttk.Label(bar3, text="搜索:", font=FONT_UI).pack(side="left")
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(bar3, textvariable=self.search_var, width=26)
        self.search_entry.pack(side="left", padx=(6, 4))
        ttk.Button(bar3, text="清除", width=5, command=self._clear_search).pack(
            side="left"
        )
        self.search_info = tk.StringVar(value="")
        ttk.Label(
            bar3, textvariable=self.search_info, font=FONT_UI, foreground=GROUP_COLOR
        ).pack(side="left", padx=8)

        self.search_var.trace_add("write", lambda *_: self._refresh_tree())
        self.search_entry.bind("<Escape>", lambda _e: self._clear_search())

    def _build_library_menu(self, parent: tk.Misc) -> None:
        """Library operations menu (export / import / audit) — UX-02."""
        button = ttk.Menubutton(parent, text="库操作 ▾")
        menu = tk.Menu(button, tearoff=False)
        menu.add_command(label="导出所选分组…", command=self._export_group)
        menu.add_command(
            label="导出整库…", command=lambda: self._export_group(whole=True)
        )
        menu.add_separator()
        menu.add_command(label="导入 zip…", command=self._import_archive)
        menu.add_separator()
        menu.add_command(label="体检（audit）", command=self._run_audit)
        button["menu"] = menu
        button.pack(side="left", padx=(8, 0))

    def _build_body(self) -> None:
        paned = ttk.PanedWindow(self.root, orient="horizontal")
        paned.pack(side="top", fill="both", expand=True, padx=10, pady=(0, 6))
        self.paned = paned

        left = ttk.Frame(paned)
        self.tree = ttk.Treeview(left, show="tree", selectmode="browse")
        vbar = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vbar.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Down>", lambda _e: self._move_selection(1))
        self.tree.bind("<Up>", lambda _e: self._move_selection(-1))
        self.tree.tag_configure("group", foreground=GROUP_COLOR)
        self.tree.tag_configure("target", foreground=TARGET_COLOR)
        for kind, color in KIND_COLORS.items():
            self.tree.tag_configure(f"kind-{kind.value}", foreground=color)
        paned.add(left, weight=1)

        right = ttk.Frame(paned)
        self.notebook = ttk.Notebook(right)
        self.notebook.pack(fill="both", expand=True)

        detail = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(detail, text="元素详情")
        self._build_detail_tab(detail)

        yaml_tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(yaml_tab, text="YAML 源码")
        yaml_actions = ttk.Frame(yaml_tab)
        yaml_actions.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Button(yaml_actions, text="保存 YAML 源", command=self._save_yaml).pack(
            side="left"
        )
        ttk.Label(
            yaml_actions,
            text="直接编辑整份 YAML（含注释）；「应用并保存」结构化编辑后此处同步刷新",
            font=FONT_UI,
            foreground=GROUP_COLOR,
        ).pack(side="left", padx=10)

        text_wrap = ttk.Frame(yaml_tab)
        text_wrap.pack(fill="both", expand=True)
        self.yaml_text = tk.Text(text_wrap, wrap="none", font=FONT_MONO, undo=True)
        ybar = ttk.Scrollbar(text_wrap, orient="vertical", command=self.yaml_text.yview)
        self.yaml_text.configure(yscrollcommand=ybar.set)
        self.yaml_text.pack(side="left", fill="both", expand=True)
        ybar.pack(side="right", fill="y")

        self._build_audit_tab()

        paned.add(right, weight=3)

    def _build_audit_tab(self) -> None:
        """Audit panel: problems listed, double-click jumps to the element."""
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="库体检")
        self.audit_tab = tab

        head = ttk.Frame(tab)
        head.pack(fill="x", pady=(0, 6))
        ttk.Button(head, text="体检", command=self._run_audit).pack(side="left")
        self.audit_summary = tk.StringVar(value="尚未体检")
        ttk.Label(
            head,
            textvariable=self.audit_summary,
            font=FONT_UI,
            foreground=GROUP_COLOR,
        ).pack(side="left", padx=10)

        wrap = ttk.Frame(tab)
        wrap.pack(fill="both", expand=True)
        self.audit_tree = ttk.Treeview(
            wrap, columns=("no", "issue"), show="headings", height=12
        )
        self.audit_tree.heading("no", text="#")
        self.audit_tree.heading("issue", text="问题（双击跳到元素）")
        self.audit_tree.column("no", width=44, anchor="center", stretch=False)
        self.audit_tree.column("issue", width=620, anchor="w")
        abar = ttk.Scrollbar(wrap, orient="vertical", command=self.audit_tree.yview)
        self.audit_tree.configure(yscrollcommand=abar.set)
        self.audit_tree.pack(side="left", fill="both", expand=True)
        abar.pack(side="right", fill="y")
        self.audit_tree.bind("<Double-1>", self._on_audit_activate)

    def _build_detail_tab(self, parent: ttk.Frame) -> None:
        header = ttk.Frame(parent)
        header.pack(fill="x")
        self.title_label = ttk.Label(
            header, text="（未选择元素）", font=("Microsoft YaHei UI", 11, "bold")
        )
        self.title_label.pack(side="left")
        self.id_label = ttk.Label(
            header, text="", font=FONT_UI, foreground=GROUP_COLOR
        )
        self.id_label.pack(side="left", padx=10)

        form = ttk.Frame(parent)
        form.pack(fill="x", pady=(10, 2))
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=1)

        ttk.Label(form, text="名称", font=FONT_UI).grid(
            row=0, column=0, sticky="w", pady=2
        )
        self.name_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.name_var).grid(
            row=0, column=1, sticky="ew", padx=(6, 16)
        )

        ttk.Label(form, text="expect", font=FONT_UI).grid(row=0, column=2, sticky="w")
        self.expect_var = tk.StringVar(value=Expect.ONE.value)
        ttk.Combobox(
            form,
            textvariable=self.expect_var,
            values=[item.value for item in Expect],
            state="readonly",
            width=8,
        ).grid(row=0, column=3, sticky="w", padx=(6, 0))

        ttk.Label(form, text="tags", font=FONT_UI).grid(
            row=1, column=0, sticky="w", pady=2
        )
        self.tags_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.tags_var).grid(
            row=1, column=1, sticky="ew", padx=(6, 16)
        )

        ttk.Label(form, text="aliases", font=FONT_UI).grid(row=1, column=2, sticky="w")
        self.aliases_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.aliases_var).grid(
            row=1, column=3, sticky="ew", padx=(6, 0)
        )

        # Parameter values for {{name}} placeholders (hidden when unused).
        self.params_holder = ttk.Frame(parent)
        self.params_holder.pack(fill="x", pady=(10, 0))
        self.params_box = ttk.LabelFrame(
            self.params_holder,
            text="参数试值（策略值中的 {{name}} 占位符，验证时按此替换）",
            padding=(8, 4),
        )
        self.params_inner = ttk.Frame(self.params_box)
        self.params_inner.pack(fill="x")
        self._param_vars: dict[str, tk.StringVar] = {}
        self._param_specs: list[ParamSpec] = []

        chain_head = ttk.Frame(parent)
        chain_head.pack(fill="x", pady=(12, 4))
        ttk.Label(
            chain_head, text="策略链（按序尝试，首个命中生效 · 双击行编辑）", font=FONT_UI
        ).pack(side="left")
        ttk.Button(chain_head, text="添加", width=5, command=self._add_strategy).pack(
            side="right"
        )
        ttk.Button(chain_head, text="编辑", width=5, command=self._edit_strategy).pack(
            side="right", padx=4
        )
        ttk.Button(
            chain_head, text="上移", width=5, command=lambda: self._move_strategy(-1)
        ).pack(side="right")
        ttk.Button(
            chain_head, text="下移", width=5, command=lambda: self._move_strategy(1)
        ).pack(side="right", padx=4)
        ttk.Button(chain_head, text="移除", width=5, command=self._remove_strategy).pack(
            side="right"
        )

        self.strategy_tree = ttk.Treeview(
            parent, columns=("idx", "engine", "value"), show="headings", height=7
        )
        for cid, title, width in (
            ("idx", "#", 36),
            ("engine", "引擎", 90),
            ("value", "值 / ref", 460),
        ):
            self.strategy_tree.heading(cid, text=title)
            self.strategy_tree.column(cid, width=width, anchor="w")
        self.strategy_tree.pack(fill="x")
        self.strategy_tree.bind("<Double-1>", lambda _e: self._edit_strategy())

        actions = ttk.Frame(parent)
        actions.pack(fill="x", pady=12)
        ttk.Button(actions, text="验证（编辑稿）", command=self._validate).pack(
            side="left"
        )
        ttk.Button(actions, text="应用并保存", command=self._apply_save).pack(
            side="left", padx=6
        )
        ttk.Button(actions, text="重命名", command=self._rename).pack(side="left")
        ttk.Button(actions, text="删除元素", command=self._delete).pack(side="right")

        self.path_var = tk.StringVar(value="")
        ttk.Label(
            parent, textvariable=self.path_var, font=FONT_SMALL, foreground=GROUP_COLOR
        ).pack(anchor="w")

        ttk.Label(
            parent,
            text=(
                "验证使用当前编辑稿（不必先保存）：浏览器元素会在页面上高亮，"
                "状态栏给出 匹配个数 / 命中策略 / 耗时。\n"
                "注：结构化重写策略链时，紧贴该段的注释可能丢失（ruamel 限制）——"
                "维护笔记建议写在文件头部。"
            ),
            font=FONT_UI,
            foreground=GROUP_COLOR,
            wraplength=600,
            justify="left",
        ).pack(anchor="w", pady=(10, 0))

    def _build_statusbar(self) -> None:
        bar = ttk.Frame(self.root, padding=(10, 5))
        bar.pack(side="bottom", fill="x")
        self.status_var = tk.StringVar(value="就绪")
        self.status_label = tk.Label(
            bar,
            textvariable=self.status_var,
            anchor="w",
            font=FONT_UI,
            fg=STATUS_COLORS["idle"],
        )
        self.status_label.pack(side="left", fill="x", expand=True)

    # ---------------------------------------------------------- project & tree

    def _choose_project(self) -> None:
        folder = filedialog.askdirectory(
            title="选择项目目录（元素库 library/ 所在目录）",
            initialdir=str(self.project_root),
            parent=self.root,
        )
        if folder:
            self._open_project(Path(folder))

    def _open_project(self, path: Path) -> None:
        """Load ``<path>/library``, creating an empty library when there is none.

        The directory is chosen by the user (startup dialog or the toolbar
        button), so "没有库" is not an error state — it is a new project. The
        skeleton is created silently and reported in the status bar; only a
        missing *project* directory is treated as a mistake, because that means
        the path itself is wrong.
        """
        try:
            root = path.resolve()
            lib_root = root if root.name == "library" else root / "library"
            if not lib_root.parent.is_dir():
                messagebox.showerror(
                    "项目目录不存在",
                    f"{lib_root.parent}\n\n这个目录不存在，所以无法在其中创建元素库。\n"
                    "请用「选择项目目录」指向一个存在的目录。",
                    parent=self.root,
                )
                return
            created = (
                create_skeleton(lib_root) if not lib_root.is_dir() else []
            )
            self.library = ElementLibrary(lib_root)
        except (ElementRPAError, OSError) as exc:
            messagebox.showerror("打开元素库失败", str(exc), parent=self.root)
            return

        self.project_root = root
        self.project_var.set(str(root))
        self.current_ref = None
        self._clear_detail()
        self._refresh_tree()
        save_last_project(root)
        if created:
            self._set_status(
                f"新建空元素库（{', '.join(created)}）· {lib_root}", "idle"
            )
        else:
            self._set_status(
                f"已加载 {len(self.library.names())} 个元素 · {self.library.root}", "idle"
            )

    def _refresh_all(self) -> None:
        if self.library is None:
            return
        self.library.refresh()
        self._refresh_tree()
        self._set_status(f"已刷新 · {len(self.library.names())} 个元素", "idle")

    # ------------------------------------------------- 库操作（UX-02：无命令行）

    def _current_group(self) -> str | None:
        """Group implied by the tree selection (``None`` = whole library)."""
        selection = self.tree.selection()
        if not selection:
            return None
        iid = selection[0]
        if iid.startswith("group:"):
            return iid[len("group:"):] or None
        if iid.startswith("target:"):
            return iid[len("target:"):].rsplit("/", 1)[0] or None
        return None

    def _export_group(self, whole: bool = False) -> None:
        """Export the selected group (or the whole library) through the library API."""
        if self.library is None:
            return
        group = None if whole else self._current_group()
        default_name = f"{(group or 'library').replace('/', '-')}-export.zip"
        destination = filedialog.asksaveasfilename(
            parent=self.root,
            title="导出元素库" + (f"（分组 {group}）" if group else "（整库）"),
            defaultextension=".zip",
            initialfile=default_name,
            filetypes=[("Zip 包", "*.zip")],
        )
        if not destination:
            return
        try:
            written = self.library.export(group, destination)
        except ElementRPAError as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)
            self._set_status(f"导出失败：{exc}", "error")
            return
        self._set_status(f"已导出 {group or '整库'} → {written}", "ok")

    def _import_archive(self) -> None:
        """Import a package into the library (merge = safe id remapping)."""
        if self.library is None:
            return
        archive = filedialog.askopenfilename(
            parent=self.root,
            title="导入元素库（冲突默认安全重映射，不覆盖现有元素）",
            filetypes=[("Zip 包", "*.zip")],
        )
        if not archive:
            return
        try:
            result = self.library.import_(archive, conflict="merge")
        except ElementRPAError as exc:
            messagebox.showerror("导入失败", str(exc), parent=self.root)
            self._set_status(f"导入失败：{exc}", "error")
            return
        self.library.refresh()
        self._refresh_tree()
        self._set_status(
            f"已导入 {len(result.imported)} 个元素"
            f" · 跳过 {len(result.skipped)}"
            f" · 重映射 {result.remapped}",
            "ok",
        )

    def _run_audit(self) -> None:
        """Scan the library and list problems in the audit tab (LIB-04 reuse)."""
        if self.library is None:
            return
        problems = self.library.audit()
        self.audit_tree.delete(*self.audit_tree.get_children())
        self._audit_refs = {}
        for index, problem in enumerate(problems, start=1):
            iid = f"issue-{index}"
            self.audit_tree.insert("", "end", iid=iid, values=(index, problem))
            target_id = problem.split(" ", 1)[0]
            try:
                self._audit_refs[iid] = self.library.ref_of(self.library.get(target_id))
            except ElementRPAError:
                continue  # problem is not tied to a single element
        self.notebook.select(self.audit_tab)

        if problems:
            self.audit_summary.set(f"发现 {len(problems)} 个问题")
            self._set_status(f"体检发现 {len(problems)} 个问题（双击可跳转）", "warn")
        else:
            self.audit_summary.set(f"体检通过 · {len(self.library.all_targets())} 个元素无问题")
            self._set_status(f"体检通过 · {len(self.library.all_targets())} 个元素无问题", "ok")

    def _on_audit_activate(self, _event: object = None) -> None:
        """Jump from an audit row to the offending element."""
        selection = self.audit_tree.selection()
        if not selection:
            return
        ref = self._audit_refs.get(selection[0])
        if ref:
            self._select_ref(ref)

    def _refresh_tree(self) -> None:
        """Rebuild the library tree, honouring the search box (UX-03 / UX-04)."""
        if not hasattr(self, "tree"):
            return  # a StringVar trace can fire before the body is built
        self.tree.delete(*self.tree.get_children())
        if self.library is None:
            return

        refs = self.library.names()
        query = self.search_var.get().strip().lower()
        shown = 0
        for key in refs:
            if query and not self._matches_query(key, query):
                continue
            shown += 1
            parts = key.split("/")
            parent = ""
            for depth, part in enumerate(parts[:-1]):
                gid = "group:" + "/".join(parts[: depth + 1])
                if not self.tree.exists(gid):
                    group_path = "/".join(parts[: depth + 1])
                    title = self.library.group_title(group_path)
                    tag = f"kind-{parts[0]}" if depth == 0 else "group"
                    self.tree.insert(
                        parent,
                        "end",
                        iid=gid,
                        text=f"{title} ({part})" if title else part,
                        open=True,
                        tags=(tag,),
                    )
                parent = gid
            self.tree.insert(
                parent, "end", iid="target:" + key, text=parts[-1], tags=("target",)
            )

        if query:
            self.search_info.set(f"{shown}/{len(refs)} 个元素")
        else:
            self.search_info.set(f"{len(refs)} 个元素")

        # Keep the current element visible without re-loading its detail (which
        # would discard unsaved edits in the form).
        if self.current_ref and self.tree.exists("target:" + self.current_ref):
            iid = "target:" + self.current_ref
            self._suspend_select = True
            try:
                self.tree.selection_set(iid)
                self.tree.see(iid)
            finally:
                self._suspend_select = False

    def _matches_query(self, ref: str, query: str) -> bool:
        """Decide whether one element matches the search box.

        Searched fields: reference path, name, id, tags, aliases, strategy
        values and the Chinese titles of every ancestor group.

        Args:
            ref: Element reference such as ``browser/poc/login/登录按钮``.
            query: Already lower-cased search text.

        Returns:
            ``True`` when any field contains ``query``.
        """
        if self.library is None:
            return False
        target = self.library.get(ref)
        haystack: list[Any] = [
            ref,
            target.name,
            target.id,
            *target.tags,
            *target.aliases,
        ]
        haystack += [str(s.ref or s.value or "") for s in target.strategies]
        parts = ref.split("/")[:-1]
        for depth in range(1, len(parts) + 1):
            title = self.library.group_title("/".join(parts[:depth]))
            if title:
                haystack.append(title)
        return any(query in str(item).lower() for item in haystack)

    def _visible_targets(self) -> list[str]:
        """Return the iids of every element currently shown in the tree."""
        found: list[str] = []

        def walk(node: str) -> None:
            for child in self.tree.get_children(node):
                if child.startswith("target:"):
                    found.append(child)
                walk(child)

        walk("")
        return found

    def _move_selection(self, delta: int) -> str:
        """Move the tree selection one element up/down (keyboard navigation)."""
        items = self._visible_targets()
        if not items:
            return "break"
        current = self.tree.selection()
        if current and current[0] in items:
            index = items.index(current[0]) + delta
        else:
            index = 0 if delta > 0 else len(items) - 1
        index = max(0, min(len(items) - 1, index))
        self._select_ref(items[index][len("target:"):])
        return "break"

    def _clear_search(self) -> None:
        """Reset the search box and rebuild the full tree."""
        if self.search_var.get():
            self.search_var.set("")
        else:
            self._refresh_tree()
        self.search_entry.focus_set()

    # -------------------------------------------------------------- selection

    def _on_tree_select(self, _event: object = None) -> None:
        if self._suspend_select:
            return
        selection = self.tree.selection()
        if not selection:
            return
        iid = selection[0]
        if not iid.startswith("target:"):
            self.current_ref = None
            self._clear_detail()
            return

        self.current_ref = iid[len("target:"):]
        self._load_detail(self.current_ref)

    def _load_detail(self, ref: str) -> None:
        if self.library is None:
            return
        target = self.library.get(ref)
        path = self.library.path_of(target)
        self._current_target = target

        self.title_label.configure(text=target.name)
        self.id_label.configure(text=f"id={target.id} · kind={target.kind.value}")
        self.name_var.set(target.name)
        self.expect_var.set(target.expect.value)
        self.tags_var.set(", ".join(target.tags))
        self.aliases_var.set(", ".join(target.aliases))

        self._draft_strategies = [
            strategy.model_dump(mode="json", exclude_none=True)
            for strategy in target.strategies
        ]
        self._render_strategies()
        self._set_param_specs(target.params)

        self.path_var.set(str(path))
        self.yaml_text.delete("1.0", "end")
        self.yaml_text.insert("1.0", path.read_text(encoding="utf-8"))
        self.notebook.select(0)

    def _clear_detail(self) -> None:
        self._current_target = None
        self._draft_strategies = []
        self.title_label.configure(text="（未选择元素）")
        self.id_label.configure(text="")
        self.name_var.set("")
        self.expect_var.set(Expect.ONE.value)
        self.tags_var.set("")
        self.aliases_var.set("")
        self.strategy_tree.delete(*self.strategy_tree.get_children())
        self.yaml_text.delete("1.0", "end")
        self.path_var.set("")
        self._param_specs = []
        self._param_vars.clear()
        for child in self.params_inner.winfo_children():
            child.destroy()
        self.params_box.pack_forget()

    def _select_ref(self, ref: str) -> None:
        """Select a target node programmatically (also loads its detail)."""
        iid = "target:" + ref
        if not self.tree.exists(iid) and self.search_var.get():
            # Hidden by the search filter — clear it rather than fail silently.
            self._clear_search()
        if self.tree.exists(iid):
            self.tree.selection_set(iid)
            self.tree.see(iid)
            self.tree.focus(iid)
            self.current_ref = ref
            self._load_detail(ref)

    # ------------------------------------------------------------ draft state

    def _draft_target(self) -> Target:
        """Build a target from the current edit widgets (not yet saved).

        Everything the editor does not touch is carried over from the stored
        target — ``capture`` (image grab rectangle), ``app`` (desktop window
        selector), ``context``, ``sap``. Rebuilding from widgets alone used to
        drop them, which silently disabled desktop verification (no window
        selector) and the image grab-locality search (no rectangle).

        Returns:
            A validated ``Target`` reflecting the on-screen edits.

        Raises:
            pydantic.ValidationError: When the edits are not valid.
        """
        if self._current_target is None:
            raise ValueError("未选择元素")
        data = self._current_target.model_dump(mode="json", exclude_none=True)
        data.update(
            {
                "name": self.name_var.get().strip() or self._current_target.name,
                "expect": self.expect_var.get(),
                "tags": _split_csv(self.tags_var.get()),
                "aliases": _split_csv(self.aliases_var.get()),
                "params": self._auto_param_specs(),
                "strategies": self._draft_strategies,
            }
        )
        return Target.model_validate(data)

    def _render_strategies(self) -> None:
        """Redraw the strategy table from ``_draft_strategies``."""
        self.strategy_tree.delete(*self.strategy_tree.get_children())
        for index, strategy in enumerate(self._draft_strategies):
            value = strategy.get("ref") or _fmt_value(strategy.get("value"))
            self.strategy_tree.insert(
                "",
                "end",
                iid=str(index),
                values=(index, strategy.get("engine"), value),
            )
        self._rebuild_param_rows()

    # ------------------------------------------------------------- parameters

    def _set_param_specs(self, specs: list[ParamSpec]) -> None:
        """Load the parameter declarations of the selected element."""
        self._param_specs = list(specs)
        self._param_vars.clear()
        self._rebuild_param_rows()

    def _collect_params(self) -> dict[str, str]:
        """Return the test values currently typed in the parameter rows."""
        return {
            name: var.get().strip()
            for name, var in self._param_vars.items()
            if var.get().strip()
        }

    def _auto_param_specs(self) -> list[dict[str, Any]]:
        """Declarations for every placeholder used by the draft strategy chain.

        Placeholders discovered in edited YAML are auto-declared so the record
        stays self-describing (DESIGN.md §5.2).
        """
        typed = self._collect_params()
        specs = [
            spec.model_dump(mode="json", exclude_none=True)
            for spec in self._param_specs
        ]
        declared = {spec.name for spec in self._param_specs}
        for strategy in self._draft_strategies:
            for name in sorted(placeholders_in(strategy.get("value"))):
                if name in declared:
                    continue
                declared.add(name)
                item: dict[str, Any] = {"name": name}
                if typed.get(name):
                    item["example"] = typed[name]
                specs.append(item)
        return specs

    def _rebuild_param_rows(self) -> None:
        """Redraw the parameter value inputs (hidden when nothing is parameterised)."""
        typed = self._collect_params()
        for child in self.params_inner.winfo_children():
            child.destroy()
        self._param_vars.clear()

        declared = {spec.name: spec for spec in self._param_specs}
        used: list[str] = []
        for strategy in self._draft_strategies:
            for name in sorted(placeholders_in(strategy.get("value"))):
                if name not in used:
                    used.append(name)

        names = [spec.name for spec in self._param_specs]
        names += [name for name in used if name not in declared]
        if not names:
            self.params_box.pack_forget()
            return

        self.params_inner.columnconfigure(1, weight=1)
        for row, name in enumerate(names):
            spec = declared.get(name)
            label = (spec.label or name) if spec else name
            if spec is not None and spec.default not in (None, ""):
                label = f"{label}（默认 {spec.default}）"
            ttk.Label(self.params_inner, text=label, font=FONT_UI).grid(
                row=row, column=0, sticky="w", pady=1
            )
            var = tk.StringVar(value=typed.get(name, ""))
            ttk.Entry(self.params_inner, textvariable=var).grid(
                row=row, column=1, sticky="ew", padx=(8, 12), pady=1
            )
            note = "已声明" if spec else "未声明（保存时自动登记）"
            ttk.Label(
                self.params_inner, text=note, font=FONT_SMALL, foreground=GROUP_COLOR
            ).grid(row=row, column=2, sticky="w")
            if not var.get() and spec is not None and spec.example:
                var.set(spec.example)
            self._param_vars[name] = var

        self.params_box.pack(fill="x")

    def _selected_strategy_index(self) -> int | None:
        selection = self.strategy_tree.selection()
        return int(selection[0]) if selection else None

    def _add_strategy(self) -> None:
        dialog = StrategyDialog(self.root, None)
        self.root.wait_window(dialog)
        if dialog.result is not None:
            self._draft_strategies.append(dialog.result)
            self._render_strategies()
            self._set_status(
                "策略已添加（未保存）· 点「验证（编辑稿）」立刻试匹配", "idle"
            )

    def _edit_strategy(self) -> None:
        index = self._selected_strategy_index()
        if index is None:
            self._set_status("请先选中一条策略", "warn")
            return
        dialog = StrategyDialog(self.root, self._draft_strategies[index])
        self.root.wait_window(dialog)
        if dialog.result is not None:
            self._draft_strategies[index] = dialog.result
            self._render_strategies()
            self.strategy_tree.selection_set(str(index))
            self._set_status("策略已修改（未保存）· 可先验证再保存", "idle")

    def _move_strategy(self, delta: int) -> None:
        index = self._selected_strategy_index()
        if index is None:
            return
        new_index = index + delta
        if not 0 <= new_index < len(self._draft_strategies):
            return
        items = self._draft_strategies
        items[index], items[new_index] = items[new_index], items[index]
        self._render_strategies()
        self.strategy_tree.selection_set(str(new_index))

    def _remove_strategy(self) -> None:
        index = self._selected_strategy_index()
        if index is None:
            self._set_status("请先选中一条策略", "warn")
            return
        del self._draft_strategies[index]
        self._render_strategies()
        self._set_status(f"策略已移除（未保存）· 剩 {len(self._draft_strategies)} 条", "idle")

    def _apply_save(self) -> None:
        """Persist the structured edits (form + strategy chain) back to YAML."""
        if self.library is None or not self.current_ref:
            self._set_status("请先选择一个元素", "warn")
            return

        try:
            draft = self._draft_target()
        except Exception as exc:  # noqa: BLE001 - validation message to user
            messagebox.showerror("编辑稿无效", str(exc), parent=self.root)
            self._set_status("编辑稿无效，未保存", "error")
            return

        try:
            updated = self.library.update_target(
                self.current_ref,
                name=draft.name,
                expect=draft.expect.value,
                tags=draft.tags,
                aliases=draft.aliases,
                params=[
                    spec.model_dump(mode="json", exclude_none=True)
                    for spec in draft.params
                ],
                strategies=[
                    strategy.model_dump(mode="json", exclude_none=True)
                    for strategy in draft.strategies
                ],
            )
        except ElementRPAError as exc:
            messagebox.showerror("保存失败", str(exc), parent=self.root)
            self._set_status("保存失败", "error")
            return

        group = "/".join(self.current_ref.split("/")[:-1])
        self.current_ref = f"{group}/{updated.name}"
        self._refresh_tree()
        self._select_ref(self.current_ref)
        self._set_status(
            f"已保存：{len(updated.strategies)} 条策略 · expect={updated.expect.value}",
            "ok",
        )

    # ---------------------------------------------------------------- actions

    def _validate(self) -> None:
        """Try the current edit draft against the live page (no save needed)."""
        if self.library is None or not self.current_ref:
            self._set_status("请先在左侧选择一个元素", "warn")
            return

        try:
            target = self._draft_target()
        except Exception as exc:  # noqa: BLE001 - validation message to user
            messagebox.showerror("编辑稿无效", str(exc), parent=self.root)
            self._set_status("编辑稿无效，无法验证", "error")
            return

        params = self._collect_params()
        started = time.perf_counter()

        if target.kind is Kind.IMAGE:
            self._validate_image(target, params, started)
            return

        if target.kind is Kind.DESKTOP:
            self._validate_desktop(target, params, started)
            return

        try:
            driver = self._get_driver()
            if isinstance(driver, ExtensionBrowserDriver):
                # 验证的是"人正在看的页面"：拔掉上次 goto 留下的标签页钉子
                driver.follow_active_tab()
            handle = driver.locate(target, timeout_ms=5000, params=params)
            if isinstance(handle, ExtensionHandle):
                # 扩展通道没有 Playwright 的 outline，用页内 overlay 画同样的框；
                # 消失由页面自己负责（HIGHLIGHT_MS），不需要 _auto_clear_highlight
                driver.highlight(handle.rect, duration_ms=HIGHLIGHT_MS)
            else:
                try:
                    handle.locator.scroll_into_view_if_needed(timeout=2000)
                except PlaywrightError:
                    pass
                handle.locator.highlight()
                self._auto_clear_highlight(handle.locator)
        except ElementRPAError as exc:
            self._set_status(f"验证失败：{type(exc).__name__}", "error")
            messagebox.showerror("验证失败", str(exc), parent=self.root)
            return

        elapsed = round((time.perf_counter() - started) * 1000)
        matched = handle.matched
        hit = f"命中策略 #{handle.strategy_index} ({handle.engine})"
        param_note = f" · 参数 {len(params)} 个" if params else ""

        if target.expect is Expect.MANY:
            self._set_status(
                f"验证通过：匹配 {matched} 个 · 可循环操作 · {hit}{param_note} · {elapsed}ms",
                "ok",
            )
        elif matched == 1:
            self._set_status(
                f"验证通过：匹配 1 个 · {hit}{param_note} · {elapsed}ms", "ok"
            )
        else:
            self._set_status(
                f"歧义警告：匹配 {matched} 个（expect: one）· 建议收窄策略 · {hit}",
                "warn",
            )

    def _desktop_driver_for(self, target: Target) -> Any:
        """Attached desktop driver for ``target.app``, cached per window."""
        from elementrpa.drivers.desktop import DesktopDriver

        app = target.app or {}
        key = f"{app.get('window_title')!r}|{app.get('window_re')!r}"
        if self._desktop_driver is None or self._desktop_key != key:
            if self._desktop_driver is not None:
                self._desktop_driver.close()
            self._desktop_driver = DesktopDriver.for_target(target)
            self._desktop_key = key
        return self._desktop_driver

    def _validate_desktop(
        self, target: Target, params: dict[str, str], started: float
    ) -> None:
        """Verify a desktop element: count matches, flash its rectangle (DESK-04).

        The flash uses screen coordinates from UIA, so the overlay must be
        click-through and must not steal focus (DESIGN.md §10.4) — otherwise
        a "verify" would break the very interaction it is meant to preview.
        """
        try:
            rendered = render_target(target, params)
            driver = self._desktop_driver_for(rendered)
            handle = driver.locate_first(rendered)
            if handle is None:
                window = (rendered.app or {}).get("window_title", "")
                self._set_status(
                    f"验证失败：未匹配到控件（窗口 {window!r}）", "error"
                )
                return
            matched = driver.count(rendered)
        except ElementRPAError as exc:
            self._desktop_driver = None
            self._desktop_key = None
            self._set_status(f"验证失败：{type(exc).__name__}", "error")
            messagebox.showerror("验证失败", str(exc), parent=self.root)
            return

        rect = handle.rect
        if rect.width > 0 and rect.height > 0:
            self.highlighter.highlight(
                rect.left, rect.top, rect.width, rect.height, physical=True
            )

        elapsed = round((time.perf_counter() - started) * 1000)
        hit = f"命中策略 #{handle.strategy_index} ({handle.strategy.engine.value})"
        param_note = f" · 参数 {len(params)} 个" if params else ""

        if target.expect is Expect.MANY:
            self._set_status(
                f"验证通过：匹配 {matched} 个 · 可循环操作 · {hit}{param_note} · "
                f"{elapsed}ms",
                "ok",
            )
        elif matched == 1:
            self._set_status(
                f"验证通过：匹配 1 个 · {hit}{param_note} · {elapsed}ms", "ok"
            )
        else:
            self._set_status(
                f"歧义警告：匹配 {matched} 个（expect: one）· 建议收窄策略 · {hit}",
                "warn",
            )

    def _validate_image(
        self, target: Target, params: dict[str, str], started: float
    ) -> None:
        """Verify an image element: match on screen, then show *where* it landed.

        On a hit the box is red at the matched rectangle; on a miss an orange
        outline marks the region the template was grabbed from, so "not found"
        is still anchored to something the user recognises instead of being an
        invisible failure. Rectangles are physical pixels, so the overlay
        converts them to logical coordinates (DESIGN.md §10.4, §15.6).
        """
        from elementrpa.drivers.image import ImageDriver

        if self.library is None:  # pragma: no cover - guarded by the caller
            return
        captured: list[int] | None = None
        note: str | None = None
        try:
            rendered = render_target(target, params)
            if rendered.capture is not None:
                captured = rendered.capture.rect
            folder = self.library.path_of(rendered).parent
            with ImageDriver(folder) as driver:
                handle = driver.locate_first(rendered)
                note = driver.last_note
        except ElementRPAError as exc:
            self._set_status(f"验证失败：{type(exc).__name__}", "error")
            messagebox.showerror("验证失败", str(exc), parent=self.root)
            return

        elapsed = round((time.perf_counter() - started) * 1000)
        if handle is None:
            self._show_grab_outline(captured)
            message = "验证失败：抓取位置没有达到阈值的匹配"
            if note:
                message = f"{message} · {note}"
            self._set_status(
                message + "（橙色框 = 抓取时的位置，可重新框选或核对 hint）",
                "error",
            )
            return

        rect = handle.rect
        if rect.width > 0 and rect.height > 0:
            self.highlighter.highlight(
                rect.left, rect.top, rect.width, rect.height, physical=True
            )

        area = "抓取位置附近" if handle.hinted else "全屏"
        hit = f"命中策略 #{handle.strategy_index} (template · {area})"
        detail = (
            f"匹配 {handle.matched} 个 · score {handle.score:.3f} · "
            f"{handle.template.file} · {hit} · {elapsed}ms"
        )
        if target.expect is Expect.MANY or handle.matched == 1:
            self._set_status(f"验证通过：{detail}", "ok")
        else:
            self._set_status(f"歧义警告：{detail}（expect: one）", "warn")

    def _show_grab_outline(self, captured: list[int] | None) -> None:
        """Outline the grab rectangle in orange (the miss-state anchor)."""
        box = grab_outline(captured)
        if box is None:
            return
        left, top, width, height = box
        self.highlighter.highlight(
            left,
            top,
            width,
            height,
            physical=True,
            color=MISS_COLOR,
            fill=False,
            border=2,
        )

    def _save_yaml(self) -> None:
        """Validate the YAML tab content and write it back to disk."""
        if self.library is None or not self.current_ref:
            self._set_status("请先选择一个元素", "warn")
            return

        text = self.yaml_text.get("1.0", "end-1c")
        try:
            target = self.library.write_text(self.current_ref, text)
        except ElementRPAError as exc:
            messagebox.showerror("保存失败", str(exc), parent=self.root)
            self._set_status("保存失败：YAML 或 schema 校验未通过", "error")
            return

        group = "/".join(self.current_ref.split("/")[:-1])
        self.current_ref = f"{group}/{target.name}"
        self._refresh_tree()
        self._select_ref(self.current_ref)
        self._set_status(f"已保存 · {target.name}", "ok")

    def _rename(self) -> None:
        if self.library is None or not self.current_ref:
            self._set_status("请先选择一个元素", "warn")
            return

        target = self.library.get(self.current_ref)
        new_name = simpledialog.askstring(
            "重命名元素",
            "新名称（同分组内唯一）：",
            initialvalue=target.name,
            parent=self.root,
        )
        if not new_name or new_name.strip() == target.name:
            return

        try:
            renamed = self.library.rename(self.current_ref, new_name.strip())
        except ElementRPAError as exc:
            messagebox.showerror("重命名失败", str(exc), parent=self.root)
            return

        group = "/".join(self.current_ref.split("/")[:-1])
        self.current_ref = f"{group}/{renamed.name}"
        self._refresh_tree()
        self._select_ref(self.current_ref)
        self._set_status(f"已重命名为「{renamed.name}」", "ok")

    def _delete(self) -> None:
        if self.library is None or not self.current_ref:
            self._set_status("请先选择一个元素", "warn")
            return

        target = self.library.get(self.current_ref)
        path = self.library.path_of(target)
        if not messagebox.askyesno(
            "删除元素",
            f"确认删除「{target.name}」？\n{path}\n\n此操作不可撤销。",
            parent=self.root,
        ):
            return

        try:
            self.library.delete(self.current_ref)
        except ElementRPAError as exc:
            messagebox.showerror("删除失败", str(exc), parent=self.root)
            return

        self.current_ref = None
        self._clear_detail()
        self._refresh_tree()
        self._set_status(f"已删除「{target.name}」", "ok")

    def _new_group(self) -> None:
        if self.library is None:
            return
        group = simpledialog.askstring(
            "新建分组",
            "分组路径（第一级必须是 browser / desktop / image）：\n"
            "目录名用 ASCII（字母/数字/._-），中文请留给元素名。\n"
            "例：browser/purchase/login",
            parent=self.root,
        )
        if not group:
            return

        try:
            parts = ElementLibrary.check_group_path(group)
        except ElementRPAError as exc:
            messagebox.showerror("无效分组路径", str(exc), parent=self.root)
            return
        if len(parts) < 2:
            messagebox.showerror(
                "无效分组路径",
                "路径格式：<browser|desktop|image>/<group>[/<subgroup>…]",
                parent=self.root,
            )
            return

        folder = self.library.root.joinpath(*parts)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            meta = folder / "_group.yaml"
            if not meta.exists():
                meta.write_text(
                    f"# 分组元信息\ntitle: {parts[-1]}\nnote: \"\"\n", encoding="utf-8"
                )
        except OSError as exc:
            messagebox.showerror("创建分组失败", str(exc), parent=self.root)
            return

        self.library.refresh()
        self._refresh_tree()
        self._set_status(f"分组已创建：{folder}", "ok")

    # ---------------------------------------------------------------- grabbing

    def _grab_browser(self) -> None:
        """Pick an element from the live page, then save it to the library.

        The pick runs on a worker thread with its **own** driver (same channel as
        the session) so the Tk window stays responsive while waiting for the
        user's click — Playwright sync objects are bound to their creating thread,
        so the connection cannot be shared with the GUI thread.

        Channel choice: CDP when a debugging port answers, otherwise the browser
        extension (PROD-06), so grabbing works in a normally-launched Chrome.
        """
        if self.library is None:
            return

        # 先确定通道（会顺带连接一次），再在 worker 里另建同通道驱动：
        # Playwright 的同步对象绑定线程，不能拿到工作线程里用。
        try:
            active = self._get_driver()
        except ElementRPAError as exc:
            messagebox.showerror("抓取失败", str(exc), parent=self.root)
            self._set_status("抓取失败：浏览器通道不可用", "error")
            return
        extension_channel = isinstance(active, ExtensionBrowserDriver)
        cdp_url = self._cdp_url()

        self._set_status(
            "抓取模式：请切到目标页面，点击要抓取的元素（Esc 取消，60 秒超时）", "idle"
        )
        self.root.update_idletasks()

        results: queue.Queue[tuple[str, Any]] = queue.Queue()

        def worker() -> None:
            driver: BrowserDriver | ExtensionBrowserDriver = (
                ExtensionBrowserDriver(autostart=True)
                if extension_channel
                else BrowserDriver(cdp_url)
            )
            try:
                driver.connect()
                try:
                    info = driver.pick_element(timeout_ms=60_000)
                    results.put(("ok", info))
                finally:
                    driver.close()
            except Exception as exc:  # noqa: BLE001 - surfaced to the user
                results.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()
        self._poll_grab(results, time.monotonic() + 75)

    def _poll_grab(
        self, results: queue.Queue[tuple[str, Any]], deadline: float
    ) -> None:
        """Poll the picker thread from the Tk event loop."""
        try:
            kind, payload = results.get_nowait()
        except queue.Empty:
            if time.monotonic() > deadline:
                self._set_status("抓取超时：未选择元素", "warn")
                return
            self.root.after(150, lambda: self._poll_grab(results, deadline))
            return

        if kind == "error":
            self._set_status("抓取失败", "error")
            messagebox.showerror("抓取失败", str(payload), parent=self.root)
            return

        info = payload
        if not info:
            self._set_status("抓取已取消（未选择元素）", "idle")
            return

        self._set_status("已选中元素，正在生成候选策略…", "idle")
        self.root.update_idletasks()
        try:
            driver = self._get_driver()
            candidates = driver.build_candidates(info)
        except ElementRPAError as exc:
            messagebox.showerror("生成候选失败", str(exc), parent=self.root)
            self._set_status("生成候选失败", "error")
            return

        if not candidates:
            self._set_status("未生成可用候选（页面可能已变化）", "warn")
            return

        dialog = GrabDialog(
            self.root,
            kind=Kind.BROWSER,
            summary=_browser_summary(info),
            source=f"{driver.current_url[:100]}   ·   {self._channel_label()}",
            candidates=candidates,
            groups=self._browser_groups(),
            default_group=self._suggest_group(),
            default_name=_suggest_name(info),
        )
        self.root.wait_window(dialog)
        if dialog.result is None:
            self._set_status("抓取已取消", "idle")
            return

        name, group, expect_value, strategies, params = dialog.result
        self._save_grabbed(name, group, expect_value, strategies, params)

    def _browser_groups(self) -> list[str]:
        """Existing ``browser/...`` group paths from the library."""
        groups: set[str] = set()
        if self.library is not None:
            for key in self.library.names():
                parts = key.split("/")
                if parts[0] == "browser" and len(parts) > 2:
                    groups.add("/".join(parts[:-1]))
        groups.add("browser/grab")
        return sorted(groups)

    def _suggest_group(self) -> str:
        if self.current_ref and self.current_ref.startswith("browser/"):
            parts = self.current_ref.split("/")
            if len(parts) > 2:
                return "/".join(parts[:-1])
        return "browser/grab"

    def _save_grabbed(
        self,
        name: str,
        group: str,
        expect_value: str,
        strategies: list[dict[str, Any]],
        params: list[dict[str, Any]] | None = None,
    ) -> None:
        """Persist a grabbed browser element into the library."""
        if self.library is None:
            return

        url = ""
        version = ""
        channel_note = ""
        if self._driver is not None:
            try:
                url = self._driver.current_url
                if isinstance(self._driver, ExtensionBrowserDriver):
                    channel_note = f"扩展通道 v{self._driver.version}"
                else:
                    version = self._driver.version
            except ElementRPAError:
                pass

        target = browser_target(
            name=name,
            expect=expect_value,
            strategies=strategies,
            url=url,
            browser_version=version,
            params=params,
        )
        if channel_note and target.capture is not None:
            # browser_target 只认识 "Chrome x.y"，扩展通道单独标注，别假装是 Chrome 版本
            target.capture.note = f"{target.capture.note} · {channel_note}"

        # Capture the element itself before writing: the screenshot is what makes
        # a broken selector diagnosable later (roadmap CAP-01).
        shot: bytes | None = None
        if self._driver is not None:
            try:
                shot = self._driver.screenshot(target, timeout_ms=3000)
            except ElementRPAError:
                shot = None

        self._persist(group, target, shot, param_count=len(params or []))

    def _persist(
        self,
        group: str,
        target: Target,
        shot: bytes | None = None,
        *,
        param_count: int = 0,
    ) -> None:
        """Write a target into the library and report the outcome."""
        if self.library is None:
            return

        try:
            created = self.library.create_target(group, target, screenshot=shot)
        except ElementRPAError as exc:
            messagebox.showerror("保存失败", str(exc), parent=self.root)
            self._set_status("保存失败", "error")
            return

        ref = f"{group.strip('/')}/{created.name}"
        self._refresh_tree()
        self._select_ref(ref)
        shot_note = ""
        if target.kind is Kind.BROWSER:
            shot_note = "，已存截图" if shot else "，截图失败（元素仍可用）"
        param_note = f" · {param_count} 个参数" if param_count else ""
        self._set_status(
            f"已入库：{created.name}（{len(created.strategies)} 条策略{param_note} · "
            f"id={created.id}{shot_note}）",
            "ok",
        )

    # ---------------------------------------------------------- desktop grab

    def _grab_desktop(self) -> None:
        """Pick a control from any open window (DESK-03).

        The window is identified with Win32 ``WindowFromPoint`` and the control
        with "smallest rectangle containing the point" — UIA's
        ``ElementFromPoint`` returns visual overlays (DESIGN.md §12.2).
        """
        if self.library is None:
            return

        self._set_status("桌面抓取：3 秒倒计时后在目标软件上点击控件（Esc 取消）", "idle")
        self.root.update_idletasks()

        try:
            from elementrpa.picker.desk_pick import pick_point

            point = pick_point(self.root, countdown=3)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            self._set_status("桌面抓取不可用", "error")
            messagebox.showerror("桌面抓取失败", str(exc), parent=self.root)
            return

        if point is None:
            self._set_status("桌面抓取已取消（未选择控件）", "idle")
            return

        self._finish_desktop_grab(*point)

    def _finish_desktop_grab(self, x: int, y: int) -> None:
        """Resolve the clicked point into a control and offer its candidates."""
        from elementrpa.drivers.desktop import DesktopDriver

        self._set_status(f"已取点 ({x}, {y})，正在识别控件…", "idle")
        self.root.update_idletasks()

        try:
            window = DesktopDriver.window_at(x, y)
            driver = DesktopDriver.attach(handle=window.handle)
            try:
                node = driver.control_at(x, y)
                candidates = driver.build_candidates(node)
            finally:
                driver.close()
        except ElementRPAError as exc:
            messagebox.showerror("识别控件失败", str(exc), parent=self.root)
            self._set_status("识别控件失败", "error")
            return

        if not candidates:
            self._set_status("未生成可用候选（控件可能已变化）", "warn")
            return

        rect = node.rect
        summary = f"[{node.control_type}] {node.label}"
        if rect:
            summary += f"   ({rect.width}×{rect.height} @ {rect.left},{rect.top})"
        source = f"窗口「{window.title}」 · {window.process_name or window.class_name}"
        source += f" · pid {window.pid}"
        if node.path:
            source += f"   ·   {node.path}"

        dialog = GrabDialog(
            self.root,
            kind=Kind.DESKTOP,
            summary=summary,
            source=source,
            candidates=candidates,
            groups=self._desktop_groups(),
            default_group=self._suggest_desktop_group(),
            default_name=suggest_desktop_name(node),
        )
        self.root.wait_window(dialog)
        if dialog.result is None:
            self._set_status("抓取已取消", "idle")
            return

        name, group, expect_value, strategies, params = dialog.result
        target = desktop_target(
            name=name,
            expect=expect_value,
            strategies=strategies,
            window=window,
            control=node,
            params=params,
        )
        self._persist(group, target, param_count=len(params))

    def _desktop_groups(self) -> list[str]:
        """Existing ``desktop/...`` group paths from the library."""
        groups: set[str] = set()
        if self.library is not None:
            for key in self.library.names():
                parts = key.split("/")
                if parts[0] == "desktop" and len(parts) > 2:
                    groups.add("/".join(parts[:-1]))
        groups.add("desktop/grab")
        return sorted(groups)

    def _suggest_desktop_group(self) -> str:
        if self.current_ref and self.current_ref.startswith("desktop/"):
            parts = self.current_ref.split("/")
            if len(parts) > 2:
                return "/".join(parts[:-1])
        return "desktop/grab"

    # ------------------------------------------------------------ image grab

    def _grab_image(self) -> None:
        """Frame a screen region and store it as a template (IMG-03).

        The picker hides itself, the user drags a rectangle, and the cropped
        PNG becomes ``tpl/<name>_<scale>.png`` next to the element YAML. Scale,
        resolution, theme **and the rectangle itself** are recorded so a later
        mismatch is diagnosable and the locate step can search near the grab
        (DESIGN.md §15, §13.6).
        """
        if self.library is None:
            return

        self._set_status("图片抓取：拖拽框选区域（Esc 取消）", "idle")
        self.root.update_idletasks()

        # Captured in the hidden window state: an overlay destroyed a moment ago
        # still needs a repaint, and a re-shown picker could end up in the shot.
        shot: dict[str, Any] = {}

        def snapshot(rect: tuple[int, int, int, int]) -> None:
            from elementrpa.drivers.desktop import Rect
            from elementrpa.drivers.image import ImageDriver

            time.sleep(SNAPSHOT_SETTLE_S)
            with ImageDriver(".") as shotter:
                shot["png"] = shotter.png_bytes(Rect(*rect))
                shot["resolution"] = (
                    shotter.screen().width,
                    shotter.screen().height,
                )

        try:
            rect = pick_rect(self.root, snapshot=snapshot)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            self._set_status("图片抓取不可用", "error")
            messagebox.showerror("图片抓取失败", str(exc), parent=self.root)
            return

        if rect is None:
            self._set_status("图片抓取已取消（未框选区域）", "idle")
            return

        if "png" not in shot:
            messagebox.showerror(
                "截图失败",
                "没有拿到截图：框选结束后截屏失败（会话可能已锁屏或远程桌面断开）\n"
                "  → 解锁屏幕后重新框选",
                parent=self.root,
            )
            self._set_status("截图失败", "error")
            return

        self._finish_image_grab(rect, shot["png"], shot["resolution"])

    def _finish_image_grab(
        self,
        rect: tuple[int, int, int, int],
        png: bytes,
        resolution: tuple[int, int],
    ) -> None:
        """Name and file an already-cropped template as an image target."""
        from elementrpa.drivers.image import system_scale

        left, top, right, bottom = rect
        width, height = right - left, bottom - top
        scale = system_scale()

        group = self._suggest_image_group()
        name = suggest_image_name(width, height)
        existing = self._existing_image(group, name)

        dialog = ImageGrabDialog(
            self.root,
            png=png,
            size=(width, height),
            scale=scale,
            groups=self._image_groups(),
            default_group=group,
            default_name=name,
            existing=existing,
            contrast=template_contrast(png),
        )
        self.root.wait_window(dialog)
        if dialog.result is None:
            self._set_status("图片抓取已取消", "idle")
            return

        chosen_name, chosen_group, threshold, as_variant = dialog.result
        if self.library is None:
            return

        filename = template_filename(chosen_name, scale)
        folder = self.library.root.joinpath(*chosen_group.strip("/").split("/"))
        template_path = folder / TEMPLATE_DIR / filename
        try:
            template_path.parent.mkdir(parents=True, exist_ok=True)
            template_path.write_bytes(png)
        except OSError as exc:
            messagebox.showerror("模板保存失败", str(exc), parent=self.root)
            self._set_status("模板保存失败", "error")
            return

        try:
            if as_variant and existing is not None:
                strategies = [
                    item.model_dump(mode="json", exclude_none=True)
                    for item in existing.strategies
                ]
                self.library.update_target(
                    existing.id,
                    strategies=append_variant(
                        strategies, filename, scale=scale, threshold=threshold
                    ),
                )
                self._refresh_tree()
                self._select_ref(self.library.ref_of(existing))
                self._set_status(
                    f"已为 {existing.name} 追加变体：{filename}（共 "
                    f"{len(self.library.get(existing.id).strategies[0].template_payload.templates)} 个）",
                    "ok",
                )
                return

            target = image_target(
                name=chosen_name,
                template_file=filename,
                scale=scale,
                rect=rect,
                resolution=resolution,
                threshold=threshold,
            )
            created = self.library.create_target(chosen_group, target)
        except ElementRPAError as exc:
            template_path.unlink(missing_ok=True)
            messagebox.showerror("保存失败", str(exc), parent=self.root)
            self._set_status("保存失败", "error")
            return

        self._refresh_tree()
        self._select_ref(f"{chosen_group}/{created.name}")
        self._set_status(
            f"已入库：{created.name}（图片模板 {filename} · "
            f"{round(scale * 100)}% · id={created.id}）",
            "ok",
        )

    def _existing_image(self, group: str, name: str) -> Target | None:
        """Same-named image element in ``group`` (candidate for a new variant)."""
        if self.library is None:
            return None
        try:
            target = self.library.get(f"{group.strip('/')}/{name}")
        except ElementRPAError:
            return None
        return target if target.kind is Kind.IMAGE else None

    def _image_groups(self) -> list[str]:
        """Existing ``image/...`` group paths from the library."""
        groups: set[str] = set()
        if self.library is not None:
            for key in self.library.names():
                parts = key.split("/")
                if parts[0] == "image" and len(parts) > 2:
                    groups.add("/".join(parts[:-1]))
        groups.add("image/grab")
        return sorted(groups)

    def _suggest_image_group(self) -> str:
        if self.current_ref and self.current_ref.startswith("image/"):
            parts = self.current_ref.split("/")
            if len(parts) > 2:
                return "/".join(parts[:-1])
        return "image/grab"

    # ------------------------------------------------------- driver lifecycle

    def _get_driver(self) -> BrowserDriver | ExtensionBrowserDriver:
        """Return a connected browser driver, choosing the available channel.

        CDP first (full capabilities), then the extension (no debugging port
        needed). Raises ``ContextGone`` with both fixes when neither answers —
        the same ordering as ``RPA(browser="auto")`` (DESIGN §19.5).
        """
        if self._driver is None:
            self._driver = self._open_browser_driver()
        return self._driver

    def _open_browser_driver(self) -> BrowserDriver | ExtensionBrowserDriver:
        cdp = BrowserDriver(self._cdp_url())
        try:
            cdp.connect()
            return cdp
        except ContextGone:
            cdp.close()

        self._set_status("CDP 不可用，改用浏览器扩展通道…", "idle")
        self.root.update_idletasks()
        extension = ExtensionBrowserDriver(autostart=True)
        extension.connect()
        return extension

    def _cdp_url(self) -> str:
        return self._driver.cdp_url if isinstance(self._driver, BrowserDriver) else DEFAULT_CDP_URL

    def _is_extension_channel(self) -> bool:
        return isinstance(self._driver, ExtensionBrowserDriver)

    def _channel_label(self) -> str:
        """Human label for the active channel (shown in the grab dialog)."""
        if isinstance(self._driver, ExtensionBrowserDriver):
            version = self._driver.version
            return f"扩展通道 v{version}" if version else "扩展通道"
        version = self._driver.version if self._driver is not None else ""
        return f"Chrome {version}" if version else "Chrome"

    def _auto_clear_highlight(self, locator: Any) -> None:
        """Remove the page highlight after :data:`HIGHLIGHT_MS` milliseconds.

        Playwright draws a persistent outline until ``hide_highlight()`` (or a
        navigation); the picker keeps it short so it never obscures the page.

        Args:
            locator: The locator that was just highlighted.
        """
        self._cancel_highlight_job()
        self._highlighted_locator = locator
        self._highlight_job = self.root.after(HIGHLIGHT_MS, self._clear_highlight)

    def _cancel_highlight_job(self) -> None:
        """Cancel a pending auto-clear timer (used before re-validating)."""
        if self._highlight_job is not None:
            try:
                self.root.after_cancel(self._highlight_job)
            except tk.TclError:  # pragma: no cover - window already destroyed
                pass
            self._highlight_job = None

    def _clear_highlight(self) -> None:
        """Hide the browser highlight (safe when the page moved on)."""
        self._highlight_job = None
        locator, self._highlighted_locator = self._highlighted_locator, None
        if locator is None:
            return
        try:
            locator.hide_highlight()
        except PlaywrightError:  # pragma: no cover - page closed / navigated
            pass

    def shutdown(self) -> None:
        """Release GUI resources and persist window/column state (UX-05)."""
        self._cancel_highlight_job()
        self._clear_highlight()
        self.highlighter.clear()
        if self._driver is not None:
            self._driver.close()
            self._driver = None
        self.state = self._capture_state()
        self.state.save(self._state_file())

    # -------------------------------------------------------------- status bar

    def _set_status(self, text: str, level: str = "idle") -> None:
        self.status_var.set(text)
        self.status_label.configure(fg=STATUS_COLORS.get(level, STATUS_COLORS["idle"]))


def _split_csv(text: str) -> list[str]:
    """Split a comma-separated widget value into stripped items."""
    return [part.strip() for part in text.split(",") if part.strip()]


def _fmt_value(value: Any) -> str:
    """Render a strategy value for the table (dicts as compact JSON)."""
    if value is None:
        return ""
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _parse_value(raw: str) -> Any:
    """Parse a strategy value: JSON object when it starts with '{', else string."""
    if raw.startswith("{"):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw
    return raw


class StrategyDialog(tk.Toplevel):
    """Modal editor for one strategy entry (engine + value/ref + threshold).

    Attributes:
        result: The created strategy dict, or ``None`` when cancelled.
    """

    def __init__(self, parent: tk.Misc, strategy: dict[str, Any] | None = None) -> None:
        super().__init__(parent)
        self.title("编辑策略" if strategy else "添加策略")
        self.transient(parent)
        self.resizable(False, False)
        self.result: dict[str, Any] | None = None

        current = strategy or {}
        self.engine_var = tk.StringVar(value=str(current.get("engine", "role")))
        self.value_var = tk.StringVar(value=_fmt_value(current.get("value")))
        self.ref_var = tk.StringVar(value=str(current.get("ref") or ""))
        self.threshold_var = tk.StringVar(value=str(current.get("threshold") or ""))

        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)

        ttk.Label(body, text="引擎", font=FONT_UI).grid(
            row=0, column=0, sticky="w", pady=3
        )
        ttk.Combobox(
            body,
            textvariable=self.engine_var,
            values=[engine.value for engine in Engine],
            state="readonly",
            width=14,
        ).grid(row=0, column=1, sticky="w", padx=(8, 0))

        ttk.Label(body, text="值", font=FONT_UI).grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(body, textvariable=self.value_var, width=54).grid(
            row=1, column=1, sticky="ew", padx=(8, 0)
        )

        ttk.Label(body, text="ref", font=FONT_UI).grid(
            row=2, column=0, sticky="w", pady=3
        )
        ttk.Entry(body, textvariable=self.ref_var, width=24).grid(
            row=2, column=1, sticky="w", padx=(8, 0)
        )

        ttk.Label(body, text="阈值", font=FONT_UI).grid(
            row=3, column=0, sticky="w", pady=3
        )
        ttk.Entry(body, textvariable=self.threshold_var, width=10).grid(
            row=3, column=1, sticky="w", padx=(8, 0)
        )

        ttk.Label(
            body,
            text=(
                'role 示例：{"role": "button", "name": "登录"}（也可填纯 role 名）；'
                "image 引擎填 ref（图片库元素 id）"
            ),
            font=FONT_SMALL,
            foreground=GROUP_COLOR,
            wraplength=430,
            justify="left",
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 0))

        buttons = ttk.Frame(body)
        buttons.grid(row=5, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(buttons, text="确定", command=self._ok).pack(side="right")
        ttk.Button(buttons, text="取消", command=self.destroy).pack(side="right", padx=6)

        self.bind("<Return>", lambda _e: self._ok())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.grab_set()

    def _ok(self) -> None:
        """Validate inputs and close with a strategy dict in ``result``."""
        engine = self.engine_var.get()
        data: dict[str, Any] = {"engine": engine}

        if engine == Engine.IMAGE.value:
            ref = self.ref_var.get().strip()
            if not ref:
                messagebox.showerror(
                    "策略无效", "image 引擎必须填写 ref（图片库元素 id）", parent=self
                )
                return
            data["ref"] = ref
            threshold = self.threshold_var.get().strip()
            if threshold:
                try:
                    data["threshold"] = float(threshold)
                except ValueError:
                    messagebox.showerror("策略无效", "阈值必须是数字", parent=self)
                    return
        else:
            raw = self.value_var.get().strip()
            if not raw:
                messagebox.showerror("策略无效", "该引擎必须填写值", parent=self)
                return
            data["value"] = _parse_value(raw)

        self.result = data
        self.destroy()


_TAG_SUFFIX = {
    "button": "按钮",
    "input": "输入框",
    "textarea": "输入框",
    "select": "下拉框",
    "a": "链接",
}


def _browser_summary(info: dict[str, Any]) -> str:
    """One-line description of a grabbed page element, for the grab dialog."""
    element_label = str(info.get("text") or info.get("ariaLabel") or "")[:40]
    return (
        str(info.get("tag") or "?")
        + (f"#{info['id']}" if info.get("id") else "")
        + f'  "{element_label}"'
    )


def _suggest_name(info: dict[str, Any]) -> str:
    """Derive a readable element name from the pick result."""
    tag = str(info.get("tag") or "").lower()
    base = (
        info.get("ariaLabel")
        or info.get("text")
        or info.get("labelText")
        or info.get("placeholder")
        or (f"{info.get('tag')}-{info.get('id')}" if info.get("id") else "")
        or str(info.get("tag") or "新元素")
    )
    name = re.sub(r'[\s/:*?"<>|]+', "-", str(base).strip())[:30].strip("-")
    suffix = _TAG_SUFFIX.get(tag, "")
    if suffix and name and not name.endswith(suffix):
        name = f"{name}{suffix}"[:30]
    return name or "新元素"


class ParamSliceDialog(tk.Toplevel):
    """Select a fragment of a strategy value and register it as a parameter.

    The value is displayed read-only: drag to select a fragment, name the
    parameter, and the value is rewritten with ``{{name}}`` plus a ``ParamSpec``
    payload to merge into the target (ROADMAP UX-01).

    Attributes:
        result: ``(new_value, {"name": ..., "example": ...})`` or ``None``.
    """

    def __init__(
        self,
        parent: tk.Misc,
        *,
        engine: str,
        value: str,
        existing: set[str],
    ) -> None:
        super().__init__(parent)
        self.title("选中片段设为参数")
        self.transient(parent)
        self.geometry("680x320")
        self.result: tuple[str, dict[str, Any]] | None = None
        self._value = value
        self._existing = set(existing)

        ttk.Label(
            self,
            text=f"策略（{engine}）— 用鼠标拖选要参数化的片段：",
            font=FONT_UI,
            padding=(12, 10, 12, 4),
        ).pack(anchor="w")

        box = ttk.Frame(self, padding=(12, 0))
        box.pack(fill="both", expand=True)
        self.text = tk.Text(box, height=5, wrap="word", font=FONT_MONO)
        self.text.insert("1.0", value)
        self.text.bind("<Key>", self._block_edit)
        self.text.bind("<ButtonRelease-1>", self._on_select)
        self.text.bind("<KeyRelease>", self._on_select)
        self.text.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")

        form = ttk.Frame(self, padding=(12, 6))
        form.pack(fill="x")
        ttk.Label(form, text="参数名", font=FONT_UI).pack(side="left")
        self.name_var = tk.StringVar(value="param")
        ttk.Entry(form, textvariable=self.name_var, width=18).pack(
            side="left", padx=(6, 16)
        )
        ttk.Label(form, text="示例值", font=FONT_UI).pack(side="left")
        self.sample_var = tk.StringVar(value="")
        ttk.Entry(form, textvariable=self.sample_var, width=28, state="readonly").pack(
            side="left", padx=6
        )

        actions = ttk.Frame(self, padding=(12, 10))
        actions.pack(fill="x")
        ttk.Button(actions, text="设为参数", command=self._apply).pack(side="right")
        ttk.Button(actions, text="取消", command=self.destroy).pack(
            side="right", padx=6
        )
        ttk.Label(
            actions,
            text="示例值会自动登记为参数默认样例，便于之后试值验证",
            font=FONT_SMALL,
            foreground=GROUP_COLOR,
        ).pack(side="left")

        self.bind("<Escape>", lambda _e: self.destroy())
        self.grab_set()
        self.text.focus_set()

    def _block_edit(self, event: tk.Event) -> str | None:
        """Allow caret movement and copy, block anything that mutates text."""
        if event.state & 0x4 and event.keysym.lower() in {"c", "x"}:
            return None
        if event.keysym in {
            "Left",
            "Right",
            "Up",
            "Down",
            "Home",
            "End",
            "Prior",
            "Next",
            "Shift_L",
            "Shift_R",
        }:
            return None
        return "break"

    def _selection(self) -> str:
        """Currently selected text, or an empty string."""
        try:
            return self.text.get("sel.first", "sel.last")
        except tk.TclError:
            return ""

    def _on_select(self, _event: object = None) -> None:
        self.sample_var.set(self._selection())

    def _apply(self) -> None:
        fragment = self._selection()
        name = self.name_var.get().strip()
        if not fragment:
            messagebox.showwarning(
                "未选中片段", "请先用鼠标在策略值中选中要参数化的片段", parent=self
            )
            return
        if name in self._existing:
            messagebox.showerror("参数名重复", f"参数 {name!r} 已存在", parent=self)
            return
        try:
            new_value = slice_to_placeholder(self._value, fragment, name)
        except ValueError as exc:
            messagebox.showerror("无法参数化", str(exc), parent=self)
            return
        if new_value == self._value:
            messagebox.showerror("无法参数化", "片段替换未生效", parent=self)
            return
        self.result = (new_value, {"name": name, "example": fragment})
        self.destroy()


class GrabDialog(tk.Toplevel):
    """Review grabbed candidates, then name and file the new element.

    Attributes:
        result: ``(name, group, expect, strategies, params)`` or ``None`` when
            cancelled. ``params`` is a list of ``{"name", "example"}`` dicts
            registered through the "设为参数…" action (ROADMAP UX-01).
    """

    def __init__(
        self,
        parent: tk.Misc,
        *,
        kind: Kind,
        summary: str,
        source: str,
        candidates: list[dict[str, Any]],
        groups: list[str],
        default_group: str,
        default_name: str,
    ) -> None:
        super().__init__(parent)
        self.title("抓取元素 — 确认候选策略")
        self.transient(parent)
        self.geometry("880x620")
        self.result: (
            tuple[str, str, str, list[dict[str, Any]], list[dict[str, Any]]] | None
        ) = None
        self._kind = kind
        self._candidates = candidates
        self._params: list[dict[str, Any]] = []
        # Auto-check every candidate that uniquely matches the page
        self._checked = [candidate["matched"] == 1 for candidate in candidates]

        ttk.Label(
            self,
            text=summary,
            font=("Microsoft YaHei UI", 11, "bold"),
            padding=(12, 10, 12, 0),
        ).pack(anchor="w")
        ttk.Label(
            self,
            text=source,
            font=FONT_SMALL,
            foreground=GROUP_COLOR,
            padding=(12, 2, 12, 0),
        ).pack(anchor="w")

        ttk.Label(
            self,
            text="候选策略（点击行切换勾选；匹配数 = 当前界面命中个数，1 为唯一）",
            font=FONT_UI,
            padding=(12, 10, 12, 4),
        ).pack(anchor="w")

        table = ttk.Frame(self, padding=(12, 0))
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(
            table,
            columns=("sel", "engine", "value", "matched", "note"),
            show="headings",
            height=10,
        )
        for cid, title, width in (
            ("sel", "✓", 30),
            ("engine", "引擎", 80),
            ("value", "值", 380),
            ("matched", "匹配数", 60),
            ("note", "说明", 150),
        ):
            self.tree.heading(cid, text=title)
            self.tree.column(cid, width=width, anchor="w", stretch=(cid == "value"))
        for index, candidate in enumerate(candidates):
            self.tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    "✓" if self._checked[index] else "☐",
                    candidate["engine"],
                    _fmt_value(candidate["value"]),
                    candidate["matched"],
                    candidate.get("note", ""),
                ),
            )
        self.tree.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.bind("<Button-1>", self._toggle)

        top_buttons = ttk.Frame(self, padding=(12, 6))
        top_buttons.pack(fill="x")
        ttk.Button(
            top_buttons,
            text="全选（匹配=1）",
            command=lambda: self._set_all("unique"),
        ).pack(side="left")
        ttk.Button(
            top_buttons, text="全选", command=lambda: self._set_all("all")
        ).pack(side="left", padx=6)
        ttk.Button(
            top_buttons, text="全不选", command=lambda: self._set_all("none")
        ).pack(side="left")
        ttk.Button(top_buttons, text="设为参数…", command=self._make_param).pack(
            side="left", padx=(18, 0)
        )
        self._param_label = ttk.Label(
            top_buttons, text="", font=FONT_SMALL, foreground=GROUP_COLOR
        )
        self._param_label.pack(side="right")

        form = ttk.Frame(self, padding=(12, 4))
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=1)

        ttk.Label(form, text="名称", font=FONT_UI).grid(
            row=0, column=0, sticky="w", pady=3
        )
        self.name_var = tk.StringVar(value=default_name)
        ttk.Entry(form, textvariable=self.name_var).grid(
            row=0, column=1, sticky="ew", padx=(6, 16)
        )

        ttk.Label(form, text="expect", font=FONT_UI).grid(row=0, column=2, sticky="w")
        self.expect_var = tk.StringVar(value=Expect.ONE.value)
        ttk.Combobox(
            form,
            textvariable=self.expect_var,
            values=[item.value for item in Expect],
            state="readonly",
            width=8,
        ).grid(row=0, column=3, sticky="w", padx=(6, 0))

        ttk.Label(form, text="分组", font=FONT_UI).grid(
            row=1, column=0, sticky="w", pady=3
        )
        self.group_var = tk.StringVar(value=default_group)
        ttk.Combobox(form, textvariable=self.group_var, values=groups, width=46).grid(
            row=1, column=1, columnspan=3, sticky="ew", padx=(6, 0)
        )

        actions = ttk.Frame(self, padding=(12, 10))
        actions.pack(fill="x")
        ttk.Button(actions, text="入库", command=self._ok).pack(side="right")
        ttk.Button(actions, text="取消", command=self.destroy).pack(side="right", padx=6)
        ttk.Label(
            actions,
            text="入库后可在详情面板继续精调（验证编辑稿 → 应用并保存）",
            font=FONT_SMALL,
            foreground=GROUP_COLOR,
        ).pack(side="left")

        self.bind("<Escape>", lambda _e: self.destroy())
        self.grab_set()

    def _toggle(self, event: tk.Event) -> None:
        row = self.tree.identify_row(event.y)
        if not row:
            return
        index = int(row)
        self._checked[index] = not self._checked[index]
        self.tree.set(row, "sel", "✓" if self._checked[index] else "☐")

    def _set_all(self, mode: str) -> None:
        for index, candidate in enumerate(self._candidates):
            if mode == "none":
                self._checked[index] = False
            elif mode == "unique":
                self._checked[index] = candidate["matched"] == 1
            else:
                self._checked[index] = True
            self.tree.set(str(index), "sel", "✓" if self._checked[index] else "☐")

    def _make_param(self) -> None:
        """Rewrite a fragment of the selected candidate's value as ``{{param}}``."""
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo(
                "设为参数", "先在列表里点选一行策略，再点这里", parent=self
            )
            return

        index = int(selection[0])
        candidate = self._candidates[index]
        dialog = ParamSliceDialog(
            self,
            engine=str(candidate["engine"]),
            value=_fmt_value(candidate["value"]),
            existing={str(spec["name"]) for spec in self._params},
        )
        self.wait_window(dialog)
        if dialog.result is None:
            return

        new_value, spec = dialog.result
        candidate["value"] = new_value
        # 原匹配数是在无参数的字面值上算的；参数化后必须重新验证才可信
        candidate["matched"] = "?"
        candidate["note"] = "已参数化，待试值验证"
        self._params.append(spec)
        self.tree.set(str(index), "value", _fmt_value(new_value))
        self.tree.set(str(index), "matched", "?")
        self.tree.set(str(index), "note", candidate["note"])
        self._refresh_param_label()

    def _refresh_param_label(self) -> None:
        """Show registered parameters in the toolbar row."""
        if not self._params:
            self._param_label.configure(text="")
            return
        shown = " · ".join(
            f"{spec['name']}={spec.get('example', '')}" for spec in self._params
        )
        self._param_label.configure(text=f"参数：{shown}")

    def _ok(self) -> None:
        name = self.name_var.get().strip()
        group = self.group_var.get().strip().strip("/")
        if not name:
            messagebox.showerror("无法入库", "请填写元素名称", parent=self)
            return
        group_error = group_kind_error(group, self._kind)
        if group_error:
            messagebox.showerror("无法入库", group_error, parent=self)
            return
        selected = [
            {"engine": candidate["engine"], "value": candidate["value"]}
            for index, candidate in enumerate(self._candidates)
            if self._checked[index]
        ]
        if not selected:
            messagebox.showerror("无法入库", "至少勾选一条策略", parent=self)
            return
        self.result = (
            name,
            group,
            self.expect_var.get(),
            selected,
            list(self._params),
        )
        self.destroy()


class ImageGrabDialog(tk.Toplevel):
    """Name and file a framed screenshot as an image element (IMG-03).

    Attributes:
        result: ``(name, group, threshold, as_variant)`` or ``None`` when
            cancelled. ``threshold`` is ``None`` unless the user typed a value;
            ``as_variant`` is true when an element with the same name already
            exists in the group and the user chose to extend it.
    """

    PREVIEW_W = 360
    PREVIEW_H = 220

    def __init__(
        self,
        parent: tk.Misc,
        *,
        png: bytes,
        size: tuple[int, int],
        scale: float,
        groups: list[str],
        default_group: str,
        default_name: str,
        existing: Target | None,
        contrast: float | None = None,
    ) -> None:
        super().__init__(parent)
        self.title("抓取图片 — 确认模板")
        self.transient(parent)
        self.resizable(False, False)
        self.result: tuple[str, str, float | None, bool] | None = None
        self._existing = existing

        width, height = size
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)

        preview = ttk.Frame(body)
        preview.pack(side="left", fill="y", padx=(0, 14))
        self._photo = self._load_preview(png, width, height)
        canvas = tk.Canvas(
            preview,
            width=self.PREVIEW_W,
            height=self.PREVIEW_H,
            bg="#101418",
            highlightthickness=1,
            highlightbackground="#30363d",
        )
        canvas.pack()
        canvas.create_image(
            self.PREVIEW_W // 2, self.PREVIEW_H // 2, image=self._photo, anchor="center"
        )
        ttk.Label(
            preview,
            text=f"{width} × {height} px · 缩放 {round(scale * 100)}%",
            font=FONT_UI,
        ).pack(anchor="w", pady=(6, 0))
        if contrast is not None:
            flat = contrast < FLAT_TEMPLATE_STD
            ttk.Label(
                preview,
                text=(
                    f"对比度 std={contrast:.1f}"
                    + ("（近乎纯色，容易误匹配）" if flat else "")
                ),
                font=FONT_SMALL,
                foreground="#c0392b" if flat else "#57606a",
            ).pack(anchor="w", pady=(2, 0))

        form = ttk.Frame(body)
        form.pack(side="left", fill="both", expand=True)

        ttk.Label(form, text="元素名称", font=FONT_UI).grid(row=0, column=0, sticky="w")
        self.name_var = tk.StringVar(value=default_name)
        ttk.Entry(form, textvariable=self.name_var, width=28).grid(
            row=1, column=0, sticky="we", pady=(2, 8)
        )

        ttk.Label(form, text="分组（必须以 image/ 开头）", font=FONT_UI).grid(
            row=2, column=0, sticky="w"
        )
        self.group_var = tk.StringVar(value=default_group)
        ttk.Combobox(
            form, textvariable=self.group_var, values=groups, width=26
        ).grid(row=3, column=0, sticky="we", pady=(2, 8))

        ttk.Label(form, text="匹配阈值（留空用默认 0.85）", font=FONT_UI).grid(
            row=4, column=0, sticky="w"
        )
        self.threshold_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.threshold_var, width=10).grid(
            row=5, column=0, sticky="w", pady=(2, 8)
        )

        self.variant_var = tk.BooleanVar(value=False)
        if existing is not None:
            count = len(existing.strategies[0].template_payload.templates)
            self.variant_var.set(True)
            ttk.Checkbutton(
                form,
                text=f"同名图片元素已存在，追加为第 {count + 1} 个变体",
                variable=self.variant_var,
            ).grid(row=6, column=0, sticky="w", pady=(2, 0))
        else:
            ttk.Label(
                form,
                text="入库后可用 `elementrpa img match` 校验命中",
                font=FONT_SMALL,
            ).grid(row=6, column=0, sticky="w", pady=(2, 0))

        buttons = ttk.Frame(self, padding=(12, 0, 12, 12))
        buttons.pack(fill="x")
        ttk.Button(buttons, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="入库", command=self._ok).pack(
            side="right", padx=(0, 6)
        )

        self.bind("<Escape>", lambda _event: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.update_idletasks()
        self.geometry(f"+{parent.winfo_rootx() + 60}+{parent.winfo_rooty() + 60}")
        self.grab_set()

    def _load_preview(self, png: bytes, width: int, height: int) -> tk.PhotoImage:
        """Decode the PNG and subsample it so a big crop still fits the canvas."""
        import base64

        photo = tk.PhotoImage(data=base64.b64encode(png).decode("ascii"))
        factor = max(
            1,
            (width + self.PREVIEW_W - 1) // self.PREVIEW_W,
            (height + self.PREVIEW_H - 1) // self.PREVIEW_H,
        )
        return photo.subsample(factor) if factor > 1 else photo

    def _ok(self) -> None:
        name = self.name_var.get().strip()
        group = self.group_var.get().strip().strip("/")
        if not name:
            messagebox.showerror("无法入库", "请填写元素名称", parent=self)
            return
        error = group_kind_error(group, Kind.IMAGE)
        if error:
            messagebox.showerror("无法入库", error, parent=self)
            return
        threshold: float | None = None
        raw = self.threshold_var.get().strip()
        if raw:
            try:
                threshold = float(raw)
            except ValueError:
                messagebox.showerror("无法入库", "阈值必须是数字（0~1）", parent=self)
                return
            if not 0.0 <= threshold <= 1.0:
                messagebox.showerror("无法入库", "阈值必须在 0~1 之间", parent=self)
                return
        self.result = (name, group, threshold, bool(self.variant_var.get()))
        self.destroy()
