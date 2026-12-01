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
#: 扩展本体（Chrome 加载 / 打包用）
EXT = ROOT / "extension"
#: PoC 的 Python 工具（bridge/serve/run_poc），扩展本体迁出后仍留在这里
POC_DIR = ROOT / "poc" / "browser_ext"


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


def test_config_js_matches_the_production_bridge_defaults() -> None:
    """两个默认值分居两处，不一致就会「装好了却连不上」。"""
    from elementrpa.extension.bridge import DEFAULT_PORT, DEFAULT_TOKEN

    config = (EXT / "config.js").read_text(encoding="utf-8")
    port_in_config = re.search(r"127\.0\.0\.1:(\d+)", config)
    token_in_config = re.search(r'token:\s*"([^"]+)"', config)
    assert port_in_config and token_in_config

    assert int(port_in_config.group(1)) == DEFAULT_PORT
    assert token_in_config.group(1) == DEFAULT_TOKEN


def test_serve_py_runs_the_production_bridge() -> None:
    """serve.py 曾经自带一份 PoC 桥：同占 8765 却答不出 /info（误诊成「桥没起」）。

    现在它必须复用生产桥，否则这个坑会以别的症状复发。
    ``serve.py`` 是 PoC 工具、留在 ``poc/browser_ext/``（扩展本体已迁到 ``extension/``）。
    """
    if str(POC_DIR) not in sys.path:
        sys.path.insert(0, str(POC_DIR))
    import serve

    from elementrpa.extension import bridge as production_bridge

    assert serve.bridge is production_bridge
    assert serve.DEFAULT_PORT == production_bridge.DEFAULT_PORT
    assert serve.DEFAULT_TOKEN == production_bridge.DEFAULT_TOKEN


def test_background_wakes_a_reclaimed_service_worker() -> None:
    """MV3 的 SW 空闲 30s 会被回收；没有 alarms 就再也不轮询（实测踩过）。"""
    background = (EXT / "background.js").read_text(encoding="utf-8")

    assert "chrome.alarms.create" in background
    assert "chrome.alarms.onAlarm" in background


def test_manifest_pins_a_fixed_extension_id() -> None:
    """解压加载的扩展 ID 随路径变；`key` 把它钉死，host 的 allowed_origins 才对得上。"""
    from elementrpa.native import install as installer

    manifest = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))

    assert manifest.get("key"), "manifest 缺 key → ID 随目录变化，native host 会 forbidden"
    assert installer.extension_id_from_key(manifest["key"]) == installer.EXTENSION_ID


def test_manifest_grants_native_messaging() -> None:
    manifest = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))

    assert "nativeMessaging" in manifest["permissions"]


def test_config_js_points_at_the_registered_host_name() -> None:
    """config.js 的 native_host 必须与 install.HOST_NAME 一致，否则 Chrome 找不到 host。"""
    from elementrpa.native.install import HOST_NAME

    config = (EXT / "config.js").read_text(encoding="utf-8")
    found = re.search(r'native_host:\s*"([^"]+)"', config)

    assert found, "config.js 缺 native_host（native 通道不会启用）"
    assert found.group(1) == HOST_NAME
