"""Run report rendering (DESIGN.md §16.9).

The HTML must be self-contained (no CDN, no JS) and must show the things a
debugger needs: status, engine, attempts, error text and the screenshot. The
JSON next to it is the machine-readable twin.
"""

from __future__ import annotations

from pathlib import Path

from elementrpa.core.report import render_html, write_report

SINGLE = {
    "flow": "登录并下单",
    "started_at": "2026-11-30T15:00:00",
    "elapsed_ms": 1234.5,
    "status": "failed",
    "steps": [
        {
            "index": 1,
            "id": "open",
            "action": "goto",
            "status": "ok",
            "attempts": 1,
            "elapsed_ms": 820.0,
        },
        {
            "index": 2,
            "id": "press",
            "action": "click",
            "target": "browser/poc/login/登录按钮",
            "status": "failed",
            "attempts": 3,
            "elapsed_ms": 2100.0,
            "engine": "css",
            "matched": 2,
            "error": "LocateTimeout: 歧义 2 个匹配",
            "screenshot": "reports/run-1/step-2_press.png",
            "degraded": True,
        },
        {
            "index": 3,
            "id": "submit",
            "action": "click",
            "target": "browser/poc/login/登录按钮",
            "status": "skipped",
            "attempts": 0,
            "elapsed_ms": 0,
        },
    ],
}

BATCH = {
    "flow": "批量下单",
    "started_at": "2026-11-30T15:05:00",
    "elapsed_ms": 4000.0,
    "status": "failed",
    "rows": [
        {
            "index": 1,
            "vars": {"order_no": "0012"},
            "status": "ok",
            "elapsed_ms": 900.0,
            "steps": [
                {
                    "index": 1,
                    "id": "read",
                    "action": "read",
                    "status": "ok",
                    "attempts": 1,
                    "elapsed_ms": 900.0,
                    "text": "0012",
                }
            ],
        },
        {
            "index": 2,
            "vars": {"order_no": "0013"},
            "status": "failed",
            "elapsed_ms": 1200.0,
            "steps": [
                {
                    "index": 1,
                    "id": "read",
                    "action": "read",
                    "status": "failed",
                    "attempts": 2,
                    "elapsed_ms": 1200.0,
                    "error": "LocateTimeout",
                }
            ],
        },
    ],
}


def test_html_is_self_contained(tmp_path: Path) -> None:
    html = render_html(SINGLE, report_dir=tmp_path)

    assert html.startswith("<!DOCTYPE html>")
    assert "<style>" in html
    assert "<script" not in html
    assert "http://" not in html and "https://" not in html


def test_single_run_shows_status_engine_and_error(tmp_path: Path) -> None:
    html = render_html(SINGLE, report_dir=tmp_path)

    assert "登录并下单" in html
    assert "failed" in html  # the overall badge
    assert "css" in html
    assert "LocateTimeout" in html
    assert "degraded" in html  # degraded hit is flagged, not hidden


def test_summary_counts_steps_failures_and_retries(tmp_path: Path) -> None:
    html = render_html(SINGLE, report_dir=tmp_path)

    assert ">3</b>" in html  # steps
    assert ">1</b>" in html  # failures / skipped share the value 1
    assert ">2</b>" in html  # retries: (3-1) + 0


def test_screenshot_is_linked_relatively(tmp_path: Path) -> None:
    shot = "reports/run-1/step-2_press.png"
    html = render_html(SINGLE, report_dir=tmp_path / "reports")

    assert shot in html
    assert f'src="{shot}"' in html


def test_batch_report_groups_rows(tmp_path: Path) -> None:
    html = render_html(BATCH, report_dir=tmp_path)

    assert "逐行结果" in html
    assert "第 1 行" in html and "第 2 行" in html
    assert "order_no=0012" in html
    assert "数据 2 行" in html
    # failed row expanded, passing row collapsed
    assert html.count("<details") == 2
    assert html.count("<details open>") == 1


def test_values_are_html_escaped(tmp_path: Path) -> None:
    payload = {
        "flow": "<script>alert(1)</script>",
        "started_at": "2026-11-30T15:00:00",
        "elapsed_ms": 1.0,
        "status": "ok",
        "steps": [
            {
                "index": 1,
                "id": "x",
                "action": "click",
                "target": "<img onerror=alert(1)>",
                "status": "ok",
                "attempts": 1,
                "elapsed_ms": 1.0,
            }
        ],
    }
    html = render_html(payload, report_dir=tmp_path)

    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
    assert "<img onerror" not in html


def test_empty_steps_do_not_crash(tmp_path: Path) -> None:
    payload = {
        "flow": "空流程",
        "started_at": "2026-11-30T15:00:00",
        "elapsed_ms": 0.0,
        "status": "ok",
        "steps": [],
    }
    assert "没有步骤记录" in render_html(payload, report_dir=tmp_path)


def test_write_report_writes_json_and_html(tmp_path: Path) -> None:
    json_path, html_path = write_report(SINGLE, tmp_path, "run-1")

    assert json_path is not None and json_path.is_file()
    assert html_path is not None and html_path.is_file()
    assert json_path.name == "run-1.json"
    assert html_path.name == "run-1.html"
    assert '"flow": "登录并下单"' in json_path.read_text(encoding="utf-8")


def test_write_report_survives_an_unwritable_directory(tmp_path: Path) -> None:
    blocked = tmp_path / "file.txt"
    blocked.write_text("x", encoding="utf-8")
    json_path, html_path = write_report(SINGLE, blocked / "reports", "run-2")

    assert json_path is None
    assert html_path is None
