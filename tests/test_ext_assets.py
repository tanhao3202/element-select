"""扩展资产的自洽性检查（不需要 Chrome，CI 可跑）。

这些是"装不上/连不上"的静态原因：manifest 引用的文件不存在、`config.js` 缺失
（早期真的发生过：config 是运行时生成的，仓库里没有 → 手动加载直接 SW 报错）、
`serve.py` 的默认端口/token 与 `config.js` 不一致。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "poc" / "browser_ext"


def test_manifest_is_mv3_and_references_existing_files() -> None:
    manifest = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["manifest_version"] == 3
    worker = manifest["background"]["service_worker"]
    assert (EXT / worker).is_file(), f"background worker missing: {worker}"

    for entry in manifest["content_scripts"]:
        for script in entry["js"]:
            assert (EXT / script).is_file(), f"content script missing: {script}"


def test_manifest_requests_the_permissions_the_code_uses() -> None:
    manifest = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))
    permissions = set(manifest["permissions"])

    # background.js 用 tabs.create/query 与 alarms 唤醒 SW
    assert {"tabs", "alarms"} <= permissions
    assert manifest["host_permissions"], "bridge fetch needs host permission"


def test_config_is_committed_with_default_bridge_settings() -> None:
    """手动加载依赖仓库里的 config.js —— 少了它 SW 一启动就报错。"""
    config = (EXT / "config.js").read_text(encoding="utf-8")

    assert "ELEMENTRPA_BRIDGE" in config
    assert "127.0.0.1" in config


def test_serve_py_defaults_match_config_js() -> None:
    """两个默认值分居两处，不一致就会「装好了却连不上」。"""
    config = (EXT / "config.js").read_text(encoding="utf-8")
    port_in_config = re.search(r"127\.0\.0\.1:(\d+)", config)
    token_in_config = re.search(r'token:\s*"([^"]+)"', config)
    assert port_in_config and token_in_config

    sys.path.insert(0, str(EXT))
    import serve

    assert serve.DEFAULT_PORT == int(port_in_config.group(1))
    assert serve.DEFAULT_TOKEN == token_in_config.group(1)


def test_background_wakes_a_reclaimed_service_worker() -> None:
    """MV3 的 SW 空闲 30s 会被回收；没有 alarms 就再也不轮询（实测踩过）。"""
    background = (EXT / "background.js").read_text(encoding="utf-8")

    assert "chrome.alarms.create" in background
    assert "chrome.alarms.onAlarm" in background
