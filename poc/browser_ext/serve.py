"""固定端口的桥服务，给「手动加载扩展」用（DESIGN.md §18.6）。

装好扩展后，Chrome 里的 service worker 会一直轮询 ``http://127.0.0.1:8765/poll``。
这个脚本就是把那个端口跑起来，顺带把测试页也服务在同一端口上：

    python poc/browser_ext/serve.py            # 起桥，等着扩展来连
    python poc/browser_ext/serve.py --selftest # 自己拉一个 Chromium 验证「装得上、连得通」

**跑的是生产桥**（`elementrpa.extension.bridge`），与 `elementrpa bridge serve` /
驱动自启是同一份实现——早期这里用的是 PoC 桥（只有 `/poll` `/result` `/page`），
同占 8765 却答不出 `/info`，导致驱动把「有桥但版本不对」误诊成「桥没起」（DESIGN §18.7）。

``--selftest`` 用**仓库里的扩展目录**（不是 .cache 副本）启动 Chromium，
所以它验证的正是你手动加载的那份文件。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
#: 扩展本体已迁到仓库根的 ``extension/``；本目录只剩 PoC 工具。
EXT_SRC = ROOT / "extension"
sys.path.insert(0, str(ROOT / "src"))

from elementrpa.extension import bridge

#: 从生产桥直接取，杜绝「两个默认值分居两处」再次漂移
DEFAULT_PORT = bridge.DEFAULT_PORT
DEFAULT_TOKEN = bridge.DEFAULT_TOKEN


def chrome_path() -> str:
    """Locate an unbranded Chromium (branded Chrome refuses --load-extension)."""
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    for pattern in ("chromium-*/chrome-win64/chrome.exe", "chromium-*/chrome-win/chrome.exe"):
        found = sorted(local.glob(pattern), reverse=True)
        if found:
            return str(found[0])
    for candidate in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ):
        if Path(candidate).is_file():
            print(
                "[警告] 只找到品牌版 Chrome：它已禁止 --load-extension，"
                "--selftest 大概率失败\n"
                "  → 手动加载不受影响（chrome://extensions 里装就行），只是自动验证跑不起来",
                file=sys.stderr,
            )
            return candidate
    raise SystemExit("找不到 Chromium / Chrome")


def launch(ext_dir: Path, url: str, profile: Path) -> subprocess.Popen:
    """Start Chromium with the given extension folder loaded."""
    profile.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(
        [
            chrome_path(),
            f"--load-extension={ext_dir}",
            f"--disable-extensions-except={ext_dir}",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate,OptimizationHints,DisableLoadExtensionCommandLineSwitch",
            "--headless=new",
            "--window-size=480,420",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def parse_value(engine: str, raw: str) -> object:
    """REPL value parsing: ``role=button,name=登录`` → dict, else the raw string."""
    if engine == "role" or "=" in raw:
        pairs = {
            key.strip(): value.strip()
            for key, _, value in (part.partition("=") for part in raw.split(","))
            if key.strip()
        }
        if engine == "role":
            pairs.setdefault("role", "")
        return pairs
    return raw


def repl(server: bridge.Bridge) -> None:
    """Tiny command loop so a human can poke the extension without Python code."""
    print(
        "交互命令：find|click|read|input|wait <engine> <value> [text]   （quit 退出）\n"
        "  例：find css #login-btn  /  click text 登录  /  read css #click-count\n"
        "      find role name=登录  /  find role role=button,name=登录"
    )
    for line in sys.stdin:
        parts = line.strip().split(maxsplit=3)
        if not parts:
            continue
        if parts[0] in ("quit", "exit", "q"):
            return
        cmd = {"read": "read_text"}.get(parts[0], parts[0])
        if cmd == "wait":
            command = {
                "strategy": {"engine": parts[1], "value": parse_value(parts[1], parts[2])},
                "state": "appear",
                "timeout_ms": 2000,
            }
        elif cmd == "input":
            command = {
                "strategy": {"engine": parts[1], "value": parse_value(parts[1], parts[2])},
                "text": parts[3] if len(parts) > 3 else "",
            }
        else:
            command = {
                "strategy": {"engine": parts[1], "value": parse_value(parts[1], parts[2])}
            }
        try:
            result = server.enqueue(cmd, command, timeout=8)
        except bridge.BridgeError as exc:
            print("  !", exc)
            continue
        print("  ", json.dumps(result, ensure_ascii=False)[:220])


def selftest(token: str, interactive: bool = False) -> int:
    """Prove that the shipped extension folder loads and answers the protocol."""
    server = bridge.Bridge(page_root=ROOT / "poc" / "browser_poc", port=0, token=token)
    server.start()
    # 用真实端口重写一份临时配置，只为了在 .cache 里验证；仓库里的 config.js 不动
    ext_copy = ROOT / ".cache" / "ext-selftest"
    ext_copy.mkdir(parents=True, exist_ok=True)
    shutil.copytree(EXT_SRC, ext_copy, dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.py", "__pycache__"))
    (ext_copy / "config.js").write_text(
        "self.ELEMENTRPA_BRIDGE = "
        + json.dumps({"base": server.base_url, "token": token, "poll_ms": 120})
        + ";\n",
        encoding="utf-8",
    )
    profile = ROOT / ".cache" / "profiles" / f"ext-selftest-{int(time.time())}"
    process = launch(ext_copy, server.page_url("test_page.html"), profile)
    try:
        if not server.wait_for_extension(timeout=25):
            print("FAIL: 扩展没有连上桥（25s 无 /poll）")
            return 1
        opened = server.enqueue("open_tab", {"url": server.page_url("test_page.html")}, timeout=10)
        if not opened.get("ok"):
            print(f"FAIL: 打不开测试页：{opened}")
            return 1
        time.sleep(0.8)
        for _ in range(20):
            pong = server.enqueue("ping", timeout=3)
            if pong.get("ok"):
                break
            time.sleep(0.25)
        found = server.enqueue(
            "find", {"strategy": {"engine": "css", "value": "#login-btn"}}, timeout=5
        )
        version = server.enqueue("info", timeout=5)
        print("扩展版本:", version.get("version") or "（旧版无 info 命令）")
        print("ping:", pong.get("text"))
        print("find:", json.dumps(found, ensure_ascii=False))
        ok = pong.get("ok") and found.get("id") == "login-btn"
        print("SELFTEST", "PASS" if ok else "FAIL")
        if ok and interactive:
            repl(server)
        return 0 if ok else 1
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        server.stop()


def serve(port: int, token: str) -> int:
    """Run the bridge on a fixed port until Ctrl+C."""
    server = bridge.Bridge(page_root=ROOT / "poc" / "browser_poc", port=port, token=token)
    try:
        server.start()
    except OSError as exc:
        print(
            f"端口 {port} 起不来：{exc}\n"
            f"  → 大概率已有桥在跑（`elementrpa bridge serve` 或驱动自启的进程内桥）："
            f"直接用那个就行\n"
            f"  → 确实要换端口：python serve.py --port 8766，并把扩展 config.js 的 base 改成 8766"
        )
        return 1
    print(f"桥已在 {server.base_url}（token={token}，生产桥实现）")
    print(f"测试页：{server.page_url('test_page.html')}")
    print("在 Chrome 里：chrome://extensions → 开发者模式 → 加载已解压的扩展程序 → 选本目录")
    print("然后打开上面的测试页；按 Ctrl+C 结束。\n")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("桥已停止")
        return 0
    finally:
        server.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description="扩展桥：给手动加载的扩展提供本地服务")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"监听端口（默认 {DEFAULT_PORT}）")
    parser.add_argument("--token", default=DEFAULT_TOKEN, help="令牌，必须与 config.js 一致")
    parser.add_argument("--selftest", action="store_true", help="自动拉一个 Chromium 验证能连上")
    parser.add_argument("--interactive", action="store_true", help="配合 --selftest：连上后进入命令行")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.token, interactive=args.interactive)
    return serve(args.port, args.token)


if __name__ == "__main__":
    raise SystemExit(main())
