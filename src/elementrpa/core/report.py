"""Run reports: JSON payload plus a self-contained HTML page (DESIGN.md §16.9).

The HTML is the artifact a human opens after a failed run, so it must work with
no network, no JavaScript and no build step: inline CSS, one file, screenshots
referenced relatively. The JSON next to it is what a pipeline consumes.
"""

from __future__ import annotations

import json
from collections import Counter
from html import escape
from pathlib import Path
from typing import Any

STATUS_COLORS = {
    "ok": ("#0f7b3f", "#e6f6ec"),
    "failed": ("#b3261e", "#fdeceb"),
    "skipped": ("#5b6470", "#eef1f4"),
    "degraded": ("#8a4b00", "#fff3e0"),
}

CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; padding: 28px 32px 48px; font: 14px/1.55 "Segoe UI",
  "Microsoft YaHei UI", system-ui, sans-serif; color: #1b1f24; background: #f6f7f9; }
h1 { font-size: 20px; margin: 0 0 4px; }
h2 { font-size: 15px; margin: 28px 0 10px; color: #313843; }
.meta { color: #5b6470; font-size: 12.5px; }
.cards { display: flex; flex-wrap: wrap; gap: 10px; margin: 18px 0 6px; }
.card { background: #fff; border: 1px solid #e2e6ea; border-radius: 8px;
  padding: 10px 14px; min-width: 128px; }
.card b { display: block; font-size: 19px; margin-top: 2px; }
.card span { color: #5b6470; font-size: 12px; }
table { width: 100%; border-collapse: collapse; background: #fff;
  border: 1px solid #e2e6ea; border-radius: 8px; overflow: hidden; }
th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid #edf0f3;
  vertical-align: top; font-size: 13px; }
th { background: #f0f3f6; font-weight: 600; color: #313843; white-space: nowrap; }
tr:last-child td { border-bottom: none; }
td.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
code { font-family: Consolas, monospace; font-size: 12.5px; }
.badge { display: inline-block; padding: 1px 8px; border-radius: 10px;
  font-size: 12px; font-weight: 600; }
.err { color: #b3261e; font-size: 12.5px; margin-top: 4px; white-space: pre-wrap; }
.shot { max-width: 240px; max-height: 120px; border: 1px solid #e2e6ea;
  border-radius: 4px; margin-top: 6px; display: block; }
details { background: #fff; border: 1px solid #e2e6ea; border-radius: 8px;
  padding: 10px 14px; margin-bottom: 12px; }
summary { cursor: pointer; font-weight: 600; }
.empty { color: #5b6470; font-style: italic; }
"""


def _badge(status: str) -> str:
    """Status chip with the palette from :data:`STATUS_COLORS`."""
    fg, bg = STATUS_COLORS.get(status, ("#313843", "#eef1f4"))
    return (
        f'<span class="badge" style="color:{fg};background:{bg}">{escape(status)}</span>'
    )


def _num(value: Any, *, suffix: str = "") -> str:
    """Right-aligned numeric cell (``—`` when absent)."""
    if value is None or value == "":
        return '<td class="num">—</td>'
    if isinstance(value, float):
        text = f"{value:.0f}"
    else:
        text = str(value)
    return f'<td class="num">{escape(text)}{suffix}</td>'


def _shot(src: str | None, report_dir: Path) -> str:
    """Screenshot thumbnail cell, with the path made relative to the report."""
    if not src:
        return "<td>—</td>"
    path = Path(src)
    try:
        relative = path.resolve().relative_to(report_dir.resolve())
        href = relative.as_posix()
    except ValueError:
        href = path.as_posix()
    return f'<td><a href="{escape(href)}">{escape(path.name)}</a>' \
           f'<img class="shot" src="{escape(href)}" alt="step screenshot"></td>'


def _steps_table(steps: list[dict[str, Any]], report_dir: Path) -> str:
    """One table for a list of step records."""
    if not steps:
        return '<p class="empty">没有步骤记录</p>'
    head = (
        "<tr><th>#</th><th>状态</th><th>动作</th><th>目标</th><th>尝试</th>"
        "<th>耗时</th><th>通道</th><th>引擎</th><th>匹配</th>"
        "<th>产出 / 错误 / 截图</th></tr>"
    )
    lines: list[str] = []
    for step in steps:
        status = str(step.get("status", ""))
        badge = _badge(status)
        if step.get("degraded"):
            badge += " " + _badge("degraded")
        extra: list[str] = []
        if step.get("text"):
            extra.append(f'<div><code>{escape(str(step["text"]))}</code></div>')
        if step.get("error"):
            extra.append(f'<div class="err">{escape(str(step["error"]))}</div>')
        shot = _shot(step.get("screenshot"), report_dir)
        lines.append(
            "<tr>"
            f'<td class="num">{escape(str(step.get("index", "")))}</td>'
            f"<td>{badge}</td>"
            f'<td><code>{escape(str(step.get("action", "")))}</code></td>'
            f'<td>{escape(str(step.get("target", "—")))}</td>'
            f'{_num(step.get("attempts"))}'
            f'{_num(step.get("elapsed_ms"), suffix=" ms")}'
            f'<td>{escape(str(step.get("transport") or "—"))}</td>'
            f'<td>{escape(str(step.get("engine") or "—"))}</td>'
            f'{_num(step.get("matched"))}'
            f'<td>{"".join(extra) or "—"}{shot if step.get("screenshot") else ""}</td>'
            "</tr>"
        )
    return f"<table>{head}{''.join(lines)}</table>"


def _stats(steps: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate counts used by the summary cards."""
    engines = Counter(
        str(step.get("engine")) for step in steps if step.get("engine")
    )
    transports = Counter(
        str(step.get("transport")) for step in steps if step.get("transport")
    )
    return {
        "steps": len(steps),
        "failed": sum(1 for step in steps if step.get("status") == "failed"),
        "skipped": sum(1 for step in steps if step.get("status") == "skipped"),
        "retries": sum(max(0, int(step.get("attempts", 1) or 1) - 1) for step in steps),
        "engines": engines,
        "transports": transports,
    }


def render_html(payload: dict[str, Any], *, report_dir: Path) -> str:
    """Render the whole report as one self-contained HTML document.

    Args:
        payload: Report payload (single run with ``steps``, or ``rows``).
        report_dir: Directory the HTML file will live in — screenshots are linked
            relative to it so the folder can be moved around.

    Returns:
        The HTML document as a string.
    """
    rows = payload.get("rows")
    flat_steps: list[dict[str, Any]] = []
    if isinstance(rows, list):
        for row in rows:
            flat_steps.extend(row.get("steps") or [])
    else:
        flat_steps = list(payload.get("steps") or [])

    stats = _stats(flat_steps)
    status = str(payload.get("status", ""))
    title = f"运行报告 · {payload.get('flow', '')}"

    parts: list[str] = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN"><head><meta charset="utf-8">',
        f"<title>{escape(title)}</title>",
        f"<style>{CSS}</style></head><body>",
        f"<h1>{escape(str(payload.get('flow', '未命名流程')))} {_badge(status)}</h1>",
        (
            f'<div class="meta">开始 {escape(str(payload.get("started_at", "")))} · '
            f'总耗时 {float(payload.get("elapsed_ms") or 0):.0f} ms'
            + (f" · 数据 {len(rows)} 行" if isinstance(rows, list) else "")
            + "</div>"
        ),
        '<div class="cards">',
        f'<div class="card"><span>步骤</span><b>{stats["steps"]}</b></div>',
        f'<div class="card"><span>失败</span><b>{stats["failed"]}</b></div>',
        f'<div class="card"><span>跳过</span><b>{stats["skipped"]}</b></div>',
        f'<div class="card"><span>重试</span><b>{stats["retries"]}</b></div>',
        "</div>",
    ]

    if stats["transports"]:
        channels = " · ".join(
            f"{escape(name)} × {count}"
            for name, count in stats["transports"].most_common()
        )
        parts.append(f'<div class="meta">浏览器通道：{channels}</div>')

    if stats["engines"]:
        chips = " · ".join(
            f"{escape(name)} × {count}" for name, count in stats["engines"].most_common()
        )
        parts.append(f'<div class="meta">命中策略分布：{chips}</div>')

    if payload.get("error"):
        parts.append(f'<p class="err">{escape(str(payload["error"]))}</p>')

    if isinstance(rows, list):
        parts.append("<h2>逐行结果</h2>")
        for row in rows:
            head = (
                f'<summary>第 {escape(str(row.get("index", "")))} 行 '
                f"{_badge(str(row.get('status', '')))} "
                f"· {float(row.get('elapsed_ms') or 0):.0f} ms"
                f"{_vars_summary(row.get('vars'))}</summary>"
            )
            parts.append(
                f"<details{' open' if row.get('status') != 'ok' else ''}>{head}"
                f"{_steps_table(row.get('steps') or [], report_dir)}</details>"
            )
    else:
        parts.append("<h2>步骤明细</h2>")
        parts.append(_steps_table(flat_steps, report_dir))

    parts.append("</body></html>")
    return "\n".join(parts)


def _vars_summary(values: Any) -> str:
    """Short ``k=v`` list shown in a row's summary line."""
    if not isinstance(values, dict) or not values:
        return ""
    pairs = ", ".join(f"{key}={value}" for key, value in list(values.items())[:6])
    return f' <span class="meta">{escape(pairs)}</span>'


def write_report(
    payload: dict[str, Any], report_dir: Path | str, run_id: str
) -> tuple[Path | None, Path | None]:
    """Write ``<run-id>.json`` and ``<run-id>.html`` next to each other.

    Args:
        payload: Report payload (already serialisable).
        report_dir: Target directory.
        run_id: Report stem, e.g. ``run-20261130-150000``.

    Returns:
        ``(json_path, html_path)``; a ``None`` means that file could not be
        written (the run itself still stands).
    """
    folder = Path(report_dir)
    json_path: Path | None = None
    html_path: Path | None = None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        json_path = folder / f"{run_id}.json"
        json_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        json_path = None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        html_path = folder / f"{run_id}.html"
        html_path.write_text(render_html(payload, report_dir=folder), encoding="utf-8")
    except OSError:
        html_path = None
    return json_path, html_path
