"""三通道一致性验收（DESIGN.md §20.6）：``cdp`` / ``extension`` / ``native`` 对同一页面同一元素。

思路：起**一个** Chromium，同时开调试端口（给 CDP）并加载扩展（给另外两条通道），
三条通道访问**同一个 URL**，逐字段比较 ``engine`` / ``strategy_index`` / ``matched`` /
``read`` 值，以及 ``click`` 之后的页面状态。

为什么要串行跑：``extension`` 与 ``native`` 共用同一个 service worker，而扩展的
``pinnedTabId`` 是 SW 里的全局变量——两条通道同时 pin 会互相踩。所以一条跑完再跑下一条。

用法::

    .venv/Scripts/python.exe scripts/parity_3way.py

退出码 0 = 三条一致；1 = 有差异（会打印差异字段）。
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from elementrpa.core.models import Engine, Expect, Kind, Strategy, Target
from elementrpa.drivers.browser import BrowserDriver
from elementrpa.drivers.extension import ExtensionBrowserDriver
from elementrpa.extension.bridge import Bridge
from elementrpa.native.client import NativeMessagingClient
from elementrpa.native.pipe import PipeServer

EXT_DIR = ROOT / "poc" / "browser_ext"
PAGE_DIR = ROOT / "poc" / "browser_poc"
TOKEN = "parity-3way"

#: 关掉会干扰自动化的一次性特性（PoC 时代沿用下来的组合）。
DISABLE_FEATURES = (
    "--disable-features=Translate,OptimizationHints,DisableLoadExtensionCommandLineSwitch"
)

BUTTON = Target(
    id="tgt_login_btn",
    name="登录按钮",
    kind=Kind.BROWSER,
    expect=Expect.ONE,
    strategies=[Strategy(engine=Engine.CSS, value="#login-btn")],
)
COUNTER = Target(
    id="tgt_click_count",
    name="点击次数",
    kind=Kind.BROWSER,
    expect=Expect.ONE,
    strategies=[Strategy(engine=Engine.CSS, value="#click-count")],
)


def chromium_path() -> str:
    """Playwright 自带的无品牌 Chromium（品牌 Chrome 禁 ``--load-extension``）。"""
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    for pattern in ("chromium-*/chrome-win64/chrome.exe", "chromium-*/chrome-win/chrome.exe"):
        found = sorted(local.glob(pattern), reverse=True)
        if found:
            return str(found[0])
    raise SystemExit("找不到 Playwright Chromium：先 `uv sync` 或 `playwright install chromium`")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_until(predicate: Any, *, timeout_s: float, interval_s: float = 0.2, what: str) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(interval_s)
    raise SystemExit(f"等待超时：{what}")


def prepare_extension(work: Path, bridge_port: int) -> Path:
    """复制一份扩展并改写 ``config.js``（仓库里那份保持 8765，手动加载要用）。"""
    target = work / "ext"
    shutil.copytree(EXT_DIR, target, ignore=shutil.ignore_patterns("*.py", "*.md", "__pycache__"))
    (target / "config.js").write_text(
        "self.ELEMENTRPA_BRIDGE = {\n"
        f'  base: "http://127.0.0.1:{bridge_port}",\n'
        f'  token: "{TOKEN}",\n'
        "  poll_ms: 120,\n"
        '  native_host: "com.elementrpa.bridge",\n'
        "};\n",
        encoding="utf-8",
    )
    return target


def run_channel(name: str, driver: Any, page_url: str) -> dict[str, Any]:
    """在一条通道上跑同一段流程，返回可比较的字段。"""
    driver.goto(page_url)
    time.sleep(0.8)  # 新标签页要等 content script 注入
    started = time.perf_counter()
    handle = driver.locate(BUTTON, timeout_ms=10_000)
    before = driver.read(COUNTER)
    driver.click(BUTTON)
    after = driver.read(COUNTER)
    return {
        "channel": name,
        "engine": handle.engine,
        "strategy_index": handle.strategy_index,
        "matched": handle.matched,
        "before": before,
        "after": after,
        "locate_s": round(time.perf_counter() - started, 2),
    }


def main() -> int:
    chrome = chromium_path()
    work = Path(tempfile.mkdtemp(prefix="parity3-"))
    bridge = Bridge(page_root=PAGE_DIR, port=0, token=TOKEN).start()
    page_url = f"{bridge.base_url}/page/test_page.html"
    # native 的驱动端管道**先**起来：这样 Chromium 里的扩展一 connectNative 就能连上，
    # 不用等它 1.5s→30s 的退避重连。
    native_server = PipeServer().start()
    processes: list[subprocess.Popen[bytes]] = []
    try:
        ext_copy = prepare_extension(work, int(bridge.base_url.rsplit(":", 1)[1]))
        debug_port = free_port()
        profile = work / "profile"
        processes.append(
            subprocess.Popen(
                [
                    chrome,
                    f"--remote-debugging-port={debug_port}",
                    f"--load-extension={ext_copy}",
                    f"--disable-extensions-except={ext_copy}",
                    f"--user-data-dir={profile}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    # 品牌 Chrome 会忽略 --load-extension，这个开关是 PoC 时代验证过的组合
                    DISABLE_FEATURES,
                    "--headless=new",
                    "--window-size=1280,900",
                    "about:blank",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        )

        wait_until(
            lambda: _http_ok(f"http://127.0.0.1:{debug_port}/json/version"),
            timeout_s=30,
            what="CDP 调试端口",
        )
        if not bridge.wait_for_extension(timeout=30):
            raise SystemExit("扩展没有来轮询桥（--load-extension 被拒？）")

        native_client = NativeMessagingClient(server=native_server, connect_timeout_s=30.0)
        wait_until(native_client.is_alive, timeout_s=30, what="native host 连接")

        results: list[dict[str, Any]] = []

        # 1) CDP
        cdp = BrowserDriver(f"http://127.0.0.1:{debug_port}")
        try:
            results.append(run_channel("cdp", cdp, page_url))
        finally:
            cdp.close()

        # 2) extension（HTTP 桥）
        http_driver = ExtensionBrowserDriver(bridge.base_url, TOKEN, autostart=False)
        try:
            http_driver.connect()
            results.append(run_channel("extension", http_driver, page_url))
        finally:
            http_driver.close()

        # 3) native（命名管道）
        native_driver = ExtensionBrowserDriver(
            autostart=False, client=native_client, transport="native"
        )
        try:
            native_driver.connect()
            results.append(run_channel("native", native_driver, page_url))
        finally:
            native_driver.close()

        return report(results)
    finally:
        for process in processes:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
        bridge.stop()
        native_server.stop()
        time.sleep(0.5)
        shutil.rmtree(work, ignore_errors=True)


def _http_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=1) as response:
            return int(getattr(response, "status", 200)) == 200
    except OSError:
        return False


#: 三条通道必须逐字相同的字段。
COMPARED = ("engine", "strategy_index", "matched", "before", "after")


def report(results: list[dict[str, Any]]) -> int:
    header = f"{'通道':<11}{'engine':<9}{'idx':<5}{'matched':<9}{'点击前':<8}{'点击后':<8}{'locate':<7}"
    print(header)
    print("-" * len(header))
    for row in results:
        print(
            f"{row['channel']:<11}{row['engine']:<9}{row['strategy_index']:<5}"
            f"{row['matched']:<9}{row['before']:<8}{row['after']:<8}{row['locate_s']:<7}"
        )

    baseline = results[0]
    diffs = {
        field: [row[field] for row in results]
        for field in COMPARED
        if len({json.dumps(row[field], ensure_ascii=False) for row in results}) > 1
    }
    print()
    if diffs:
        print("✗ 不一致：")
        for field, values in diffs.items():
            print(f"  {field}: {values}")
        return 1
    expected = {"engine": "css", "strategy_index": 0, "matched": 1, "before": "0", "after": "1"}
    wrong = {k: baseline[k] for k, v in expected.items() if baseline[k] != v}
    if wrong:
        print(f"✗ 三条一致，但与页面期望不符：{wrong}")
        return 1
    print("✓ 三通道一致：engine / strategy_index / matched / read / click 后状态全部相同")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
