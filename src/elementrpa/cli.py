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
import time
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
desk_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="桌面（UIA）：窗口枚举与控件树 dump",
)
img_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="图片（模板匹配）：在当前屏幕上定位图片元素",
)
cred_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="凭据：DPAPI 加密存储，绑定当前 Windows 用户",
)
bridge_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="浏览器扩展桥（路径 B）：本地 HTTP 桥，供扩展轮询",
)
app.add_typer(lib_app, name="lib")
app.add_typer(desk_app, name="desk")
app.add_typer(img_app, name="img")
app.add_typer(cred_app, name="cred")
native_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="浏览器原生消息（PROD-02）：注册 host、查看连接状态",
)
app.add_typer(bridge_app, name="bridge")
app.add_typer(native_app, name="native")


@dataclass
class State:
    """Global CLI options shared by every command."""

    project: Path | None = None


def _show_version(value: bool) -> None:
    """Print the version and exit (eager: works without a subcommand)."""
    if not value:
        return
    from elementrpa import __version__

    typer.echo(f"elementrpa {__version__}")
    raise typer.Exit


@app.callback()
def main(
    ctx: typer.Context,
    project: Annotated[
        Path | None,
        typer.Option("--project", "-p", help="项目根目录（含 library/），默认为当前目录"),
    ] = None,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_show_version,
            is_eager=True,
            help="打印版本号并退出",
        ),
    ] = False,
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
    """体检元素库与流程：空策略链、截图/模板缺失、悬空引用、坏流程。"""
    from elementrpa.core.flows import FLOW_DIR, FlowLibrary

    lib = _library(ctx)
    problems = lib.audit()
    flows = FlowLibrary(lib.root / FLOW_DIR, library=lib)
    flow_problems = flows.audit()
    total_flows = len(flows.names())
    if not problems and not flow_problems:
        typer.secho(
            f"体检通过：{len(lib.all_targets())} 个元素 · {total_flows} 个流程无问题",
            fg=typer.colors.GREEN,
        )
        return

    typer.secho(
        f"发现 {len(problems) + len(flow_problems)} 个问题：", fg=typer.colors.YELLOW
    )
    for problem in problems:
        typer.echo(f"  - {problem}")
    for problem in flow_problems:
        typer.echo(f"  - 流程 {problem}")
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


# --------------------------------------------------------------------- desk


@desk_app.command("windows")
def desk_windows(
    as_json: Annotated[bool, typer.Option("--json", help="输出 JSON")] = False,
    min_size: Annotated[
        int, typer.Option("--min-size", help="跳过宽或高小于该像素值的窗口（滤掉浮层）")
    ] = 0,
) -> None:
    """列出当前可见的顶层窗口（handle / pid / class / 标题）。"""
    from elementrpa.drivers.desktop import DesktopDriver

    try:
        windows = DesktopDriver.windows(min_width=min_size, min_height=min_size)
    except ElementRPAError as exc:
        _fail(exc)
        return

    if as_json:
        payload = [w.as_dict() for w in windows]
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    typer.echo(f"{'HWND':<10} {'PID':<7} {'CLASS':<32} 标题")
    for win in windows:
        typer.echo(
            f"{hex(win.handle):<10} {win.pid:<7} {win.class_name[:32]:<32} "
            f"{win.title[:48]}"
        )
    typer.echo(f"共 {len(windows)} 个窗口")


@desk_app.command("dump")
def desk_dump(
    window: Annotated[
        str | None,
        typer.Option("--window", "-w", help="窗口标题（子串匹配，不区分大小写）"),
    ] = None,
    pid: Annotated[
        int | None, typer.Option("--pid", help="按进程 id 选择窗口")
    ] = None,
    handle: Annotated[
        str | None, typer.Option("--handle", help="按窗口句柄（支持 0x 前缀）")
    ] = None,
    max_depth: Annotated[
        int | None, typer.Option("--max-depth", "-d", help="最大深度（默认全量）")
    ] = None,
    limit: Annotated[
        int | None, typer.Option("--limit", help="最多输出多少个控件")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="输出 JSON")] = False,
) -> None:
    """dump 指定窗口的 UIA 控件树（只读，不点击、不修改界面）。

    示例：`elementrpa desk dump -w 影刀 --max-depth 3`
    """
    from elementrpa.drivers.desktop import DesktopDriver, format_tree

    handle_int: int | None = None
    if handle:
        try:
            handle_int = int(handle, 0)
        except ValueError:
            typer.secho(
                f"错误：--handle 不是合法整数：{handle!r}", fg=typer.colors.RED, err=True
            )
            raise typer.Exit(code=2) from None

    if window is None and pid is None and handle_int is None:
        typer.secho(
            "错误：需要 --window / --pid / --handle 之一", fg=typer.colors.RED, err=True
        )
        raise typer.Exit(code=2)

    try:
        with DesktopDriver.attach(title=window, pid=pid, handle=handle_int) as drv:
            nodes, elapsed = drv.dump(max_depth=max_depth, limit=limit)
            if as_json:
                payload = {
                    "window": drv.info.as_dict(),
                    "elapsed_ms": round(elapsed * 1000, 1),
                    "controls": [node.as_dict() for node in nodes],
                }
                typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
                return

            typer.echo(
                f"窗口：{drv.info.title!r}  hwnd={hex(drv.info.handle)}  pid={drv.info.pid}"
            )
            typer.echo(
                f"class={drv.info.class_name}  rect={drv.info.rect.as_tuple()}"
            )
            for line in format_tree(nodes):
                typer.echo(line)
            typer.echo(f"共 {len(nodes)} 个控件，耗时 {elapsed * 1000:.0f}ms")
    except ElementRPAError as exc:
        _fail(exc)


# ---------------------------------------------------------------------- img


@img_app.command("match")
def img_match(
    ctx: typer.Context,
    ref: Annotated[str, typer.Argument(help="图片元素引用（路径 / id / 元素名）")],
    threshold: Annotated[
        float | None,
        typer.Option("--threshold", "-t", help="覆盖阈值（0~1，默认用 YAML 里的值）"),
    ] = None,
    timeout_ms: Annotated[
        int, typer.Option("--timeout", help="重试预算（毫秒），默认 5000")
    ] = 5000,
    shot: Annotated[
        Path | None, typer.Option("--shot", help="把命中区域裁成 PNG 存到该路径")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="输出 JSON")] = False,
) -> None:
    """在当前屏幕上匹配图片元素（只读：不点击、不改界面）。

    示例：`elementrpa img match image/poc/搜索指令 --json`

    未命中时退出码为 1，便于脚本 / CI 判断。
    """
    from elementrpa.core.models import Kind
    from elementrpa.drivers.image import ImageDriver

    lib = _library(ctx)
    try:
        target = lib.get(ref)
        if target.kind is not Kind.IMAGE:
            typer.secho(
                f"错误：{ref!r} 是 {target.kind.value} 元素，img match 只处理 image 元素",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=2)
        if threshold is not None:
            target = _with_threshold(target, threshold)
        driver = ImageDriver(lib.path_of(target).parent)
    except ElementRPAError as exc:
        _fail(exc)
        return

    try:
        handle = driver.locate_first(target)
        # 诊断信息由这次搜索产出，count() 会再搜一次并清掉它
        note = driver.last_note
        matched = driver.count(target)
        if shot is not None:
            region = handle.rect if handle is not None else None
            written = driver.save_png(shot, region)
        else:
            written = None
    except ElementRPAError as exc:
        _fail(exc)
        return
    finally:
        driver.close()

    if handle is None:
        if as_json:
            typer.echo(
                json.dumps(
                    {"ok": False, "matched": 0, "note": note}, ensure_ascii=False
                )
            )
        else:
            typer.secho("未命中：屏幕上没有达到阈值的匹配", fg=typer.colors.YELLOW)
            if note:
                typer.echo(f"  {note}")
            if target.capture is not None and target.capture.rect:
                typer.echo(
                    f"  抓取位置：{tuple(target.capture.rect)}"
                    "（元素换了位置就重新框选；确需全屏匹配可在策略里设 hint: false）"
                )
        raise typer.Exit(code=1)

    if as_json:
        payload = {
            "ok": True,
            "target": lib.ref_of(target),
            "scale": driver.scale,
            **handle.as_dict(),
            "shot": str(written) if written else None,
        }
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    typer.secho(
        f"命中：{lib.ref_of(target)}  rect={handle.rect.as_tuple()}  "
        f"score={handle.score:.3f}  matched={matched}",
        fg=typer.colors.GREEN,
    )
    area = "抓取位置附近" if handle.hinted else "全屏"
    typer.echo(
        f"  模板：{handle.template.file}（scale={handle.template.scale}）"
        f" · 策略 #{handle.strategy_index} · {area} · 当前缩放 {driver.scale}"
    )
    if written is not None:
        typer.echo(f"  截图：{written}")


def _with_threshold(target: Any, threshold: float) -> Any:
    """Return a copy of ``target`` with every template threshold overridden."""
    data = target.model_dump(mode="json", exclude_none=True)
    for strategy in data.get("strategies", []):
        if strategy.get("engine") != "template":
            continue
        strategy["threshold"] = threshold
        for variant in (strategy.get("value") or {}).get("templates", []):
            variant["threshold"] = threshold
    return type(target).model_validate(data)


# -------------------------------------------------------------------- chrome


@app.command("chrome")
def chrome_debug(
    port: Annotated[int, typer.Option("--port", help="CDP 调试端口")] = 9222,
    profile: Annotated[
        Path | None,
        typer.Option("--profile", help="调试用 profile 目录（默认在数据根下）"),
    ] = None,
    timeout: Annotated[
        float, typer.Option("--timeout", help="等待端口就绪的秒数；0 表示启动后立即返回")
    ] = 15.0,
) -> None:
    """启动带 CDP 调试端口的 Chrome（独立 profile，不影响你日常用的浏览器）。

    Chrome 136+ 不允许在默认 profile 上开调试端口，所以这里一定使用单独的
    profile 目录。它是 Playwright / CDP 通道的前置条件，不涉及扩展。
    """
    from elementrpa import chrome as chrome_launcher

    try:
        proc = chrome_launcher.launch(port=port, profile=profile)
    except FileNotFoundError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc

    target = (
        Path(profile) if profile is not None else chrome_launcher.debug_profile_dir()
    )
    typer.echo(f"Chrome 已启动（PID {proc.pid}）")
    typer.echo(f"  调试端口：http://127.0.0.1:{port}")
    typer.echo(f"  profile：{target}")

    if timeout <= 0:
        return
    if chrome_launcher.wait_for_port(port, timeout_s=timeout):
        typer.secho("端口已就绪，可以用 elementrpa run / picker 连了", fg=typer.colors.GREEN)
        return
    typer.secho(
        f"等了 {timeout:g}s 端口仍未就绪，可能是：\n"
        "  · 端口被别的程序占着（换 --port 试试）\n"
        "  · 该 profile 已有另一个 Chrome 实例在跑（先关掉它）",
        fg=typer.colors.YELLOW,
        err=True,
    )
    raise typer.Exit(code=1)


# --------------------------------------------------------------------- setup


@app.command("setup")
def setup_install() -> None:
    """首次安装：建库骨架 + 部署扩展 + 注册 native host。

    便携包解压后跑一次即可。重复执行安全——已存在的目录、已注册的项都会复用。
    最后一步（在浏览器里加载扩展）必须由人完成：chrome://extensions 是特权
    页面，任何程序都无法代替点击。
    """
    from elementrpa.native import install as installer
    from elementrpa.paths import data_root

    library = data_root() / "library"
    created: list[str] = []
    for name in ("browser", "desktop", "image", "flows"):
        target = library / name
        if not target.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            created.append(name)
    if created:
        typer.secho(f"库目录：{library}（新建 {', '.join(created)}）", fg=typer.colors.GREEN)
    else:
        typer.echo(f"库目录：{library}（已存在）")

    try:
        deployed = installer.deploy_extension()
        result = installer.install()
    except (FileNotFoundError, ValueError) as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc

    typer.secho(
        f"扩展：{deployed['dir']}（v{deployed['version']}，{len(deployed['files'])} 个文件）",
        fg=typer.colors.GREEN,
    )
    typer.secho(f"manifest：{result['manifest']}", fg=typer.colors.GREEN)
    for name, key in result["browsers"].items():
        typer.echo(f"  {name} → HKCU\\{key}")

    typer.echo("")
    typer.echo("还差一步，只能在浏览器里手动完成：")
    typer.echo("  1. Chrome 打开 chrome://extensions，右上角开启「开发者模式」")
    typer.echo("  2. 点「加载已解压的扩展程序」，选中上面那个扩展目录")
    typer.echo("  3. 跑 `elementrpa native info`，看到「扩展：在线」即完成")


# ---------------------------------------------------------------------- run


def _parse_vars(pairs: list[str]) -> dict[str, str]:
    """Parse repeated ``--var k=v`` options, rejecting malformed pairs."""
    values: dict[str, str] = {}
    for pair in pairs:
        name, separator, value = pair.partition("=")
        if not separator or not name.strip():
            raise typer.BadParameter(f"--var 需要 k=v 形式，收到 {pair!r}")
        values[name.strip()] = value
    return values


@app.command("run")
def run_flow(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="流程名（library/flows/<name>.yaml）")],
    var: Annotated[
        list[str] | None,
        typer.Option("--var", "-v", help="覆盖流程变量：k=v，可重复"),
    ] = None,
    data: Annotated[
        Path | None,
        typer.Option("--data", help="数据文件（.csv / .xlsx）：每行跑一次流程"),
    ] = None,
    sheet: Annotated[
        str | None, typer.Option("--sheet", help="xlsx 的工作表名（默认活动表）")
    ] = None,
    limit: Annotated[
        int | None, typer.Option("--limit", help="只跑前 N 行数据（调试用）")
    ] = None,
    report_dir: Annotated[
        Path, typer.Option("--report-dir", help="报告与失败截图目录")
    ] = Path("reports"),
    no_shot: Annotated[
        bool, typer.Option("--no-shot", help="失败时不截图")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="输出 JSON 结果")] = False,
) -> None:
    """执行一个流程（library/flows/<name>.yaml），写出 JSON + HTML 报告。

    退出码：0 全通过 / 1 有步骤失败 / 2 流程文件、数据或引用无效。

    示例：`elementrpa run 登录并下单 -v user=demo`
          `elementrpa run 登录并下单 --data orders.xlsx --limit 5`
    """
    from elementrpa import RPA
    from elementrpa.core.data import read_table
    from elementrpa.core.errors import FlowInvalid
    from elementrpa.core.flows import FLOW_DIR, FlowLibrary
    from elementrpa.core.runner import FlowRunner

    lib = _library(ctx)
    flows = FlowLibrary(lib.root / FLOW_DIR, library=lib)
    variables = _parse_vars(var or [])
    try:
        flow = flows.get(name)
        table = read_table(data, sheet=sheet, limit=limit) if data else None
    except FlowInvalid as exc:
        typer.secho(f"流程无效：{exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc

    state = ctx.obj if isinstance(ctx.obj, State) else State()
    # ``None`` → data root (exe directory when frozen, cwd from source).
    root = state.project
    try:
        with RPA(root) as session:
            runner = FlowRunner(
                session, report_dir=report_dir, capture_failures=not no_shot
            )
            result = (
                runner.run_batch(flow, table, variables=variables)
                if table
                else runner.run(flow, variables=variables)
            )
    except FlowInvalid as exc:
        # 数据缺列等问题在跑第一行之前就要给出退出码 2（DESIGN §16.8）
        typer.secho(f"数据/流程无效：{exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc

    if as_json:
        payload = result.as_dict()
        payload["ok"] = result.ok
        payload["report"] = str(result.report_path) if result.report_path else None
        payload["html"] = str(result.html_path) if result.html_path else None
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
    elif table is not None:
        marks = {"ok": "[ok]  ", "failed": "[FAIL]"}
        typer.secho(
            f"流程 {flow.name}：{len(result.rows)}/{len(table)} 行 · "
            f"{result.status} · {result.elapsed_ms:.0f}ms",
            fg=typer.colors.GREEN if result.ok else typer.colors.RED,
        )
        for row in result.rows:
            failed_step = next(
                (step for step in row.result.steps if step.status == "failed"), None
            )
            line = (
                f"  {marks.get(row.result.status, row.result.status)} 第 "
                f"{row.index} 行 · {row.result.elapsed_ms:6.0f}ms"
            )
            if failed_step is not None:
                line += f" · 失败于 {failed_step.index}. {failed_step.action}"
                if failed_step.error:
                    line += f"\n         {failed_step.error.splitlines()[0]}"
            typer.echo(line)
        if result.report_path:
            typer.echo(f"  报告：{result.report_path}")
        if result.html_path:
            typer.echo(f"  网页：{result.html_path}")
    else:
        marks = {"ok": "[ok]  ", "failed": "[FAIL]", "skipped": "[skip]"}
        typer.secho(
            f"流程 {flow.name}：{len(flow.steps)} 步 · {result.status} · "
            f"{result.elapsed_ms:.0f}ms",
            fg=typer.colors.GREEN if result.ok else typer.colors.RED,
        )
        for step in result.steps:
            line = (
                f"  {marks.get(step.status, step.status)} {step.index}. "
                f"{step.action:<12} {step.id:<14} {step.elapsed_ms:7.0f}ms"
            )
            if step.attempts > 1:
                line += f" · 试 {step.attempts} 次"
            if step.error:
                line += f"\n         {step.error.splitlines()[0]}"
            if step.screenshot:
                line += f"\n         截图：{step.screenshot}"
            typer.echo(line)
        if result.report_path:
            typer.echo(f"  报告：{result.report_path}")
        if result.html_path:
            typer.echo(f"  网页：{result.html_path}")

    raise typer.Exit(code=0 if result.ok else 1)


# --------------------------------------------------------------------- cred


@cred_app.command("set")
def cred_set(
    name: Annotated[str, typer.Argument(help="凭据名（字母/下划线开头，可写进 {{creds.name}}）")],
) -> None:
    """录入一条凭据（交互输入两次，不回显；不接受命令行明文）。"""
    from elementrpa.core.credentials import CredentialStore

    try:
        store = CredentialStore()
        first = typer.prompt("密码", hide_input=True)
        second = typer.prompt("再输一次", hide_input=True)
        if first != second:
            typer.secho("两次输入不一致，未保存", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=1)
        replaced = store.set(name, first)
    except ElementRPAError as exc:
        _fail(exc)
        return

    note = "（覆盖了旧值）" if replaced else ""
    typer.secho(
        f"已保存凭据 {name}{note} · 位置 {store.path}", fg=typer.colors.GREEN
    )


@cred_app.command("list")
def cred_list() -> None:
    """列出已保存的凭据名（不打印任何值）。"""
    from elementrpa.core.credentials import CredentialStore

    try:
        store = CredentialStore()
        names = store.names()
    except ElementRPAError as exc:
        _fail(exc)
        return

    if not names:
        typer.echo(f"没有凭据（位置 {store.path}）")
        return
    typer.echo(f"共 {len(names)} 条（位置 {store.path}）：")
    for item in names:
        typer.echo(f"  - {item}")


@cred_app.command("rm")
def cred_remove(
    name: Annotated[str, typer.Argument(help="要删除的凭据名")],
) -> None:
    """删除一条凭据。"""
    from elementrpa.core.credentials import CredentialStore

    try:
        removed = CredentialStore().remove(name)
    except ElementRPAError as exc:
        _fail(exc)
        return

    if not removed:
        typer.secho(f"没有这条凭据：{name}", fg=typer.colors.YELLOW, err=True)
        raise typer.Exit(code=1)
    typer.secho(f"已删除凭据 {name}", fg=typer.colors.GREEN)


# -------------------------------------------------------------------- bridge


@bridge_app.command("serve")
def bridge_serve(
    port: Annotated[
        int, typer.Option("--port", help="监听端口（需与扩展 config.js 一致）")
    ] = 8765,
    token: Annotated[
        str, typer.Option("--token", help="令牌（需与扩展 config.js 一致）")
    ] = "dev-poc",
    pages: Annotated[
        Path | None,
        typer.Option("--pages", help="额外服务的静态页面目录（挂在 /page/ 下）"),
    ] = None,
) -> None:
    """起本地桥，等扩展来轮询（Ctrl+C 结束）。

    驱动在 browser="extension" 时会自己起桥；这条命令用于"先起桥、多个脚本共用"
    或排查「扩展连不上」的场景。
    """
    from elementrpa.extension.bridge import Bridge

    try:
        bridge = Bridge(page_root=pages, port=port, token=token).start()
    except OSError as exc:
        typer.secho(
            f"端口 {port} 起不来：{exc}\n"
            "  → 很可能已有桥在跑（`elementrpa bridge info` 看一下，能通就直接复用）\n"
            "  → 要另起一个：换端口 `--port 8766`，并同步改扩展 config.js 的 base",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=1) from exc

    typer.secho(f"桥已在 {bridge.base_url}（token={token}）", fg=typer.colors.GREEN)
    typer.echo(
        "  Chrome → chrome://extensions → 开发者模式 → 加载已解压的扩展程序"
        " → 选仓库里的 extension/（正式用请选 `elementrpa native install` 部署的安装目录）"
    )
    typer.echo("  验证：elementrpa bridge info")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        typer.echo("\n桥已停止")
    finally:
        bridge.stop()


@bridge_app.command("info")
def bridge_info(
    port: Annotated[int, typer.Option("--port", help="桥端口")] = 8765,
    token: Annotated[str, typer.Option("--token", help="桥令牌")] = "dev-poc",
) -> None:
    """探测桥与扩展是否在线（退出码 1 表示不通）。"""
    from elementrpa.extension.client import ExtensionBridgeClient

    client = ExtensionBridgeClient(f"http://127.0.0.1:{port}", token)
    try:
        status = client.info()
    except ElementRPAError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(f"桥：{status.get('base_url')}  轮询次数={status.get('polls')}")
    if status.get("extension_connected"):
        typer.secho("扩展：在线", fg=typer.colors.GREEN)
        return
    typer.secho(
        "扩展：未连接（桥在，但没有扩展轮询）", fg=typer.colors.YELLOW, err=True
    )
    raise typer.Exit(code=1)


# -------------------------------------------------------------------- native


@native_app.command("install")
def native_install(
    browser: Annotated[
        list[str],
        typer.Option("--browser", help="注册到哪个浏览器（chrome / edge，可重复）"),
    ] = ["chrome"],  # noqa: B006 - typer 需要默认值
) -> None:
    """注册 native host（部署扩展 + 写 manifest + 当前用户注册表，不需要管理员）。"""
    from elementrpa.native import install as installer

    try:
        deployed = installer.deploy_extension()
        result = installer.install(browsers=tuple(dict.fromkeys(browser)))
    except (FileNotFoundError, ValueError) as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc

    typer.secho(
        f"扩展：{deployed['dir']}（v{deployed['version']}，{len(deployed['files'])} 个文件）",
        fg=typer.colors.GREEN,
    )
    typer.secho(f"manifest：{result['manifest']}", fg=typer.colors.GREEN)
    for name, key in result["browsers"].items():
        typer.echo(f"  {name} → HKCU\\{key}")
    from elementrpa.paths import is_frozen

    if is_frozen():
        typer.echo(
            "下一步：chrome://extensions → 加载已解压的扩展程序 → 选上面那个扩展目录；"
            "然后 `elementrpa native info`"
        )
    else:
        typer.echo(
            "下一步：chrome://extensions → 加载已解压的扩展程序 → 选上面那个扩展目录"
            "（不要选仓库里的 extension/，那里会被 git 覆盖）；然后 `elementrpa native info`"
        )


@native_app.command("uninstall")
def native_uninstall() -> None:
    """移除 manifest 与注册表项（不动扩展本身）。"""
    from elementrpa.native import install as installer

    removed = installer.uninstall()
    if not removed:
        typer.echo("没有可移除的注册（本来就没装）")
        return
    typer.secho(f"已移除 {len(removed)} 项：", fg=typer.colors.GREEN)
    for item in removed:
        typer.echo(f"  - {item}")


@native_app.command("info")
def native_info(
    timeout: Annotated[float, typer.Option("--timeout", help="等 host 连接的秒数")] = 3.0,
) -> None:
    """查看注册状态，并尝试与扩展握手（退出码 1 表示不通）。"""
    from elementrpa.native import install as installer
    from elementrpa.native.pipe import PipeBusy, PipeServer, PipeTimeout

    state = installer.status()
    typer.echo(f"宿主：{state['host_name']}   扩展 ID：{state['extension_id']}")
    if state["manifest_exists"]:
        typer.echo(f"manifest：{state['manifest']}")
        typer.echo(f"  启动器：{state['host_path']}（{'存在' if state['host_exists'] else '缺失'}）")
    else:
        typer.secho("manifest：缺失 → 先 elementrpa native install", fg=typer.colors.YELLOW)
    if state["registered"]:
        for name, path in state["registered"].items():
            typer.echo(f"注册表[{name}]：{path}")
    else:
        typer.secho("注册表：未注册 → 先 elementrpa native install", fg=typer.colors.YELLOW)

    ext = state["extension"]
    if ext["installed"]:
        if ext["in_sync"]:
            tail = "与源一致"
        else:
            tail = f"源已到 v{ext['source_version']} → 重新跑 native install 再点「重新加载」"
        typer.echo(f"扩展目录：{ext['installed_dir']}（v{ext['version']}，{tail}）")
    else:
        typer.secho("扩展目录：未部署 → 先 elementrpa native install", fg=typer.colors.YELLOW)

    try:
        server = PipeServer().start()
    except PipeBusy as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    try:
        if not server.wait_for_client(timeout=timeout):
            typer.secho(
                f"host 未连接（{timeout:.0f}s 等待）：扩展没加载 / 注册后没重启浏览器",
                fg=typer.colors.YELLOW,
                err=True,
            )
            raise typer.Exit(code=1)
        try:
            info = server.request("info", timeout=10.0)
        except PipeTimeout as exc:
            typer.secho(f"host 在，但扩展没回应：{exc}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=1) from exc
        typer.secho(
            f"扩展：在线，版本 {info.get('version')}（{info.get('name')}）",
            fg=typer.colors.GREEN,
        )
    finally:
        server.stop()


if __name__ == "__main__":  # pragma: no cover - module entry
    app()
