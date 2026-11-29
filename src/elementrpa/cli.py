"""Command line interface: library management (DESIGN.md §9.5).

Examples:
    elementrpa lib list
    elementrpa lib tree browser/poc
    elementrpa lib audit
    elementrpa lib export browser/poc -o poc.zip
    elementrpa lib import poc.zip --group browser/shared/poc
    elementrpa lib rename-group browser/poc/login browser/poc/signin
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import typer

from elementrpa.core.errors import ElementRPAError
from elementrpa.library.library import CONFLICT_MODES, ElementLibrary, ImportResult
from elementrpa.paths import resolve_library_root

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="elementRPA：元素库管理与 RPA 工具",
)
lib_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="元素库管理（list / tree / audit / export / import / rename-group）",
)
app.add_typer(lib_app, name="lib")


@dataclass
class State:
    """Global CLI options shared by every command."""

    project: Path | None = None


@app.callback()
def main(
    ctx: typer.Context,
    project: Annotated[
        Path | None,
        typer.Option("--project", "-p", help="项目根目录（含 library/），默认为当前目录"),
    ] = None,
) -> None:
    """Store global options for subcommands."""
    ctx.obj = State(project=project)


def _library(ctx: typer.Context) -> ElementLibrary:
    """Open the library for the configured project, or exit with a clear error."""
    state: State = ctx.obj or State()
    root = resolve_library_root(state.project)
    try:
        return ElementLibrary(root)
    except ElementRPAError as exc:
        typer.secho(f"错误：{exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc


def _fail(exc: ElementRPAError) -> None:
    """Print a domain error and exit with code 1."""
    typer.secho(f"错误：{exc}", fg=typer.colors.RED, err=True)
    raise typer.Exit(code=1)


# --------------------------------------------------------------------- list


@lib_app.command("list")
def list_targets(
    ctx: typer.Context,
    group: Annotated[str | None, typer.Argument(help="只列某个分组（含子分组）")] = None,
    as_json: Annotated[bool, typer.Option("--json", help="输出 JSON")] = False,
) -> None:
    """列出元素（id / kind / expect / 策略数 / 引用）。"""
    lib = _library(ctx)
    try:
        targets = lib.leaves_under(group) if group else lib.all_targets()
    except ElementRPAError as exc:
        _fail(exc)
        return

    if group and not targets and not lib.child_groups(group):
        typer.secho(f"错误：分组不存在或为空：{group!r}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)

    if as_json:
        payload = [
            {
                "id": target.id,
                "ref": lib.ref_of(target),
                "name": target.name,
                "kind": target.kind.value,
                "expect": target.expect.value,
                "strategies": len(target.strategies),
            }
            for target in targets
        ]
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    typer.echo(f"{'ID':<12} {'KIND':<8} {'EXPECT':<7} {'策略':>4}  引用")
    for target in targets:
        typer.echo(
            f"{target.id:<12} {target.kind.value:<8} {target.expect.value:<7} "
            f"{len(target.strategies):>4}  {lib.ref_of(target)}"
        )
    typer.echo(f"共 {len(targets)} 个元素")


# --------------------------------------------------------------------- tree


@lib_app.command("tree")
def tree(
    ctx: typer.Context,
    group: Annotated[str | None, typer.Argument(help="只显示某个分组的子树")] = None,
) -> None:
    """以树形显示分组与元素（分组显示 _group.yaml 的中文标题）。"""
    lib = _library(ctx)
    prefix = (group or "").strip("/")
    if prefix and prefix not in lib.group_prefixes():
        typer.secho(f"错误：分组不存在：{prefix!r}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)

    if prefix:
        title = lib.group_title(prefix)
        typer.echo(f"{title} ({prefix})/" if title else f"{prefix}/")
    _print_tree(lib, prefix, 1 if prefix else 0)
    typer.echo(f"共 {len(lib.leaves_under(prefix))} 个元素")


def _print_tree(lib: ElementLibrary, group: str, depth: int) -> None:
    """Recursively echo one group level (names + ids)."""
    children = lib.child_groups(group)
    targets = lib.child_targets(group)
    entries: list[tuple[str, Any]] = [("group", name) for name in children]
    entries += [("target", target) for target in targets]

    for index, (kind, item) in enumerate(entries):
        last = index == len(entries) - 1
        branch = "└── " if last else "├── "
        indent = "    " * depth
        if kind == "group":
            path = f"{group}/{item}" if group else str(item)
            title = lib.group_title(path)
            label = f"{title} ({item})" if title else str(item)
            typer.echo(f"{indent}{branch}{label}/")
            _print_tree(lib, path, depth + 1)
        else:
            target = item
            typer.echo(f"{indent}{branch}{target.name}  [{target.id}]")


# -------------------------------------------------------------------- audit


@lib_app.command("audit")
def audit(ctx: typer.Context) -> None:
    """体检元素库：空策略链、截图/模板缺失、悬空引用。"""
    lib = _library(ctx)
    problems = lib.audit()
    if not problems:
        typer.secho(f"体检通过：{len(lib.all_targets())} 个元素无问题", fg=typer.colors.GREEN)
        return

    typer.secho(f"发现 {len(problems)} 个问题：", fg=typer.colors.YELLOW)
    for problem in problems:
        typer.echo(f"  - {problem}")
    raise typer.Exit(code=1)


# ------------------------------------------------------------------- export


@lib_app.command("export")
def export(
    ctx: typer.Context,
    group: Annotated[str | None, typer.Argument(help="要导出的分组；留空导出整库")] = None,
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="输出 zip 路径（默认按分组名生成）")
    ] = None,
) -> None:
    """把分组（或整库）打包成可跨项目复用的 zip（含 manifest 校验和）。"""
    lib = _library(ctx)
    dest = output or Path(f"{(group or 'library').replace('/', '-')}-export.zip")
    try:
        dest = lib.export(group, dest)
    except ElementRPAError as exc:
        _fail(exc)
        return
    typer.secho(f"已导出 {group or '整库'} -> {dest}", fg=typer.colors.GREEN)


# ------------------------------------------------------------------- import


@lib_app.command("import")
def import_(
    ctx: typer.Context,
    archive: Annotated[Path, typer.Argument(exists=True, help="要导入的 zip 包")],
    group: Annotated[
        str | None, typer.Option("--group", "-g", help="挂到哪个分组（如 browser/shared/poc）")
    ] = None,
    conflict: Annotated[
        str,
        typer.Option(
            "--conflict",
            "-c",
            help=f"冲突策略：{' / '.join(CONFLICT_MODES)}（merge=重映射 id，最安全）",
        ),
    ] = "merge",
) -> None:
    """导入元素库包；id 冲突时整包重映射并同步包内引用。"""
    lib = _library(ctx)
    try:
        result: ImportResult = lib.import_(archive, group=group, conflict=conflict)
    except ElementRPAError as exc:
        _fail(exc)
        return

    typer.secho(
        f"已导入 {len(result.imported)} 个元素 -> {result.root or '原路径'}",
        fg=typer.colors.GREEN,
    )
    if result.remapped:
        pairs = ", ".join(
            f"{old}->{new}" for old, new in result.id_map.items() if old != new
        )
        typer.echo(f"  id 重映射 {result.remapped} 个：{pairs}")
    if result.skipped:
        typer.echo(f"  跳过 {len(result.skipped)} 个：{', '.join(result.skipped)}")


# -------------------------------------------------------------- rename-group


@lib_app.command("rename-group")
def rename_group(
    ctx: typer.Context,
    old: Annotated[str, typer.Argument(help="原分组路径（如 browser/poc/login）")],
    new: Annotated[str, typer.Argument(help="新分组路径（同 kind，目录名 ASCII）")],
) -> None:
    """重命名分组目录（元素与截图随之移动，引用按 id 不受影响）。"""
    lib = _library(ctx)
    try:
        path = lib.rename_group(old, new)
    except ElementRPAError as exc:
        _fail(exc)
        return
    typer.secho(f"已重命名：{old} -> {new}", fg=typer.colors.GREEN)
    typer.echo(f"  目录：{path}")


if __name__ == "__main__":  # pragma: no cover - module entry
    app()
