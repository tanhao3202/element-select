"""PoC: drive a page through the MV3 extension instead of CDP (DESIGN.md §18).

What this proves (and nothing more):

1. the extension loads and keeps a transport alive,
2. the **same library element** resolves through ``role`` / ``text`` / ``css``
   to the same DOM node,
3. ``click`` really changes page state (the counter goes up),
4. ``read_text`` returns what the page shows,
5. ambiguity (``count > 1``) and misses (``count == 0``) are reported instead of
   silently guessing.

Run: ``python poc/browser_ext/run_poc.py`` (needs Chrome; exits 1 on failure).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
#: 扩展本体在仓库根的 ``extension/``（2026-12-01 从 poc/browser_ext 迁出）；
#: 本目录只剩 PoC 的 Python 工具，仍要靠它 ``import bridge``。
HERE = Path(__file__).resolve().parent
EXT_SRC = ROOT / "extension"
PAGE_ROOT = ROOT / "poc" / "browser_poc"
EXT_DIR = ROOT / ".cache" / "ext-poc"
CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "src"))

import bridge

from elementrpa.library.library import ElementLibrary


def chrome_path() -> str:
    """Locate a Chromium that still allows ``--load-extension``.

    Branded Google Chrome (M137+) refuses command-line extension loading with
    "--load-extension is not allowed in Google Chrome, ignoring", so the PoC
    prefers Playwright's bundled Chromium (unbranded) and only falls back to the
    installed Chrome with a loud warning.
    """
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    for pattern in ("chromium-*/chrome-win64/chrome.exe", "chromium-*/chrome-win/chrome.exe"):
        found = sorted(local.glob(pattern), reverse=True)
        if found:
            return str(found[0])
    for candidate in CHROME_CANDIDATES:
        if Path(candidate).is_file():
            print(
                "[警告] 只有品牌版 Chrome：它已禁止 --load-extension，"
                "PoC 大概率连不上桥\n"
                "  → 装一个 Chromium（或 Chrome for Testing），或手动在 chrome://extensions 加载",
                file=sys.stderr,
            )
            return candidate
    found = shutil.which("chrome")
    if found:
        return found
    raise SystemExit("找不到 Chromium / Chrome，请把路径加进 CHROME_CANDIDATES")


def prepare_extension(port: int, token: str) -> Path:
    """Copy the extension into .cache and inject the bridge config.

    Uses ``dirs_exist_ok`` instead of delete-then-copy: a Chrome profile holds
    thousands of files, and bulk deletes are exactly what the local sandbox
    guard blocks (and what silently kills the run).
    """
    EXT_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        EXT_SRC,
        EXT_DIR,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("*.py", "__pycache__", "config.js"),
    )
    config = {
        "base": f"http://127.0.0.1:{port}",
        "token": token,
        "poll_ms": 120,
    }
    (EXT_DIR / "config.js").write_text(
        "self.ELEMENTRPA_BRIDGE = " + json.dumps(config) + ";\n", encoding="utf-8"
    )
    return EXT_DIR


def launch(url: str) -> subprocess.Popen:
    """Start Chromium with the extension loaded (headless, fresh profile).

    A brand-new profile directory per run keeps the run hermetic without ever
    deleting a profile (see :func:`prepare_extension`).
    """
    profile = ROOT / ".cache" / "profiles" / f"ext-poc-{int(time.time())}"
    profile.mkdir(parents=True, exist_ok=True)
    args = [
        chrome_path(),
        f"--load-extension={EXT_DIR}",
        f"--disable-extensions-except={EXT_DIR}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        # Chrome 137+ 在官方版里屏蔽了 --load-extension，需要显式关掉该开关
        "--disable-features=Translate,OptimizationHints,DisableLoadExtensionCommandLineSwitch",
        "--headless=new",
        "--enable-logging=stderr",
        "--log-level=1",
        # 窗口故意开小：页面才会溢出，scroll 才测得出效果
        "--window-size=480,420",
        url,
    ]
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def strategies_of(ref: str) -> list[dict]:
    """Strategy dicts of a library element (as the driver would send them)."""
    library = ElementLibrary(ROOT / "library")
    target = library.get(ref)
    return [
        {"engine": strategy.engine.value, "value": strategy.value}
        for strategy in target.strategies
    ]


def main() -> int:
    rows: list[tuple[str, str, str]] = []
    failures: list[str] = []

    def check(label: str, ok: bool, detail: str) -> None:
        rows.append((label, "PASS" if ok else "FAIL", detail))
        if not ok:
            failures.append(label)

    def report() -> int:
        """Print the result table and return the exit code."""
        print(f"\n{'结果':<24}{'判定':<8}说明")
        print("-" * 92)
        for label, verdict, detail in rows:
            print(f"{label:<24}{verdict:<8}{detail}")
        print("-" * 92)
        print(f"合计 {len(rows)} 项，失败 {len(failures)} 项")
        return 0 if not failures else 1

    with bridge.Bridge(page_root=PAGE_ROOT) as server:
        prepare_extension(server.port, server.token)
        process = launch("about:blank")
        try:
            if not server.wait_for_extension(timeout=25):
                check("扩展连上桥", False, "25s 内没有 /poll（--load-extension 被拒？）")
                return report()

            # 用扩展自己开标签页：命令行 URL 在 headless 下不可靠
            opened = server.enqueue("open_tab", {"url": server.page_url("test_page.html")}, timeout=10)
            check("扩展打开测试页", bool(opened.get("ok")), str(opened.get("tabs"))[:80])
            time.sleep(0.5)

            # 等页面把 content script 注进去
            ready = False
            pong = {}
            for _ in range(40):
                try:
                    pong = server.enqueue("ping", timeout=3)
                except bridge.BridgeError:
                    time.sleep(0.25)
                    continue
                if pong.get("ok") and "elementSelect" in str(pong.get("text", "")):
                    ready = True
                    break
                time.sleep(0.25)
            if not ready:
                tabs = server.enqueue("list_tabs", timeout=5)
                check(
                    "content script 就绪",
                    False,
                    "ping 无响应；标签页：" + str(tabs.get("tabs"))[:120],
                )
                return report()
            check("content script 就绪", True, str(pong.get("text", ""))[:60])

            # 1) 同一个库元素，三条策略都要命中同一个节点
            strategies = strategies_of("browser/poc/login/登录按钮")
            hits = []
            for strategy in strategies:
                result = server.enqueue("find", {"strategy": strategy})
                hits.append(result)
                check(
                    f"find · {strategy['engine']}",
                    result.get("ok") and result.get("count") == 1
                    and result.get("id") == "login-btn",
                    f"count={result.get('count')} id={result.get('id')} "
                    f"rect={result.get('rect')}",
                )
            same_rect = len({json.dumps(hit.get("rect"), sort_keys=True) for hit in hits}) == 1
            check("三条策略指向同一矩形", same_rect, json.dumps(hits[0].get("rect")))

            # 2) 点击真的改变页面状态
            before = server.enqueue("read_text", {"strategy": {"engine": "css", "value": "#click-count"}})
            server.enqueue("click", {"strategy": {"engine": "text", "value": "登录"}})
            after = server.enqueue("read_text", {"strategy": {"engine": "css", "value": "#click-count"}})
            check(
                "click 改变页面状态",
                before.get("text") == "0" and after.get("text") == "1",
                f"{before.get('text')} → {after.get('text')}",
            )

            server.enqueue("click", {"strategy": {"engine": "css", "value": "#login-btn"}})
            again = server.enqueue("read_text", {"strategy": {"engine": "css", "value": "#click-count"}})
            check("连续点击累计", again.get("text") == "2", f"count={again.get('text')}")

            # 3) read_text 读回页面文字
            label = server.enqueue(
                "read_text",
                {"strategy": {"engine": "text", "value": "点击次数:", "match": "contains"}},
            )
            check(
                "read_text 读到文字（text 引擎按最深命中）",
                "点击次数: 2" in str(label.get("text", "")),
                json.dumps(label, ensure_ascii=False)[:130],
            )

            # 3b) input：整段设值（中文也要进得去），再读回
            typed = server.enqueue(
                "input",
                {"strategy": {"engine": "label", "value": "用户名"}, "text": "中文用户-42"},
            )
            back = server.enqueue(
                "read_text", {"strategy": {"engine": "css", "value": "#username"}}
            )
            check(
                "input 中文整段写入",
                typed.get("ok") is True and back.get("text") == "中文用户-42",
                f"value={back.get('text')}",
            )

            # 3c) scroll：窗口真的滚了
            moved = server.enqueue("scroll", {"amount": 320})
            check(
                "scroll 改变 scrollY",
                int(str(moved.get("text", "0"))) > 0,
                f"scrollY={moved.get('text')}",
            )

            # 3d) wait_for：出现立刻返回；超时如实报错
            appeared = server.enqueue(
                "wait_for",
                {
                    "strategy": {"engine": "css", "value": "#login-btn"},
                    "state": "appear",
                    "timeout_ms": 1000,
                },
            )
            timed_out = server.enqueue(
                "wait_for",
                {
                    "strategy": {"engine": "css", "value": "#nope"},
                    "state": "appear",
                    "timeout_ms": 400,
                },
            )
            check("wait_for · appear", appeared.get("ok") is True, str(appeared.get("count")))
            check(
                "wait_for · 超时报错",
                timed_out.get("ok") is False and "超时" in str(timed_out.get("error", "")),
                str(timed_out.get("error"))[:60],
            )

            # 4) 0 命中 / 歧义 都要如实报告，不能猜
            missing = server.enqueue("find", {"strategy": {"engine": "css", "value": "#nope"}})
            check("未命中报 count=0", missing.get("count") == 0, f"count={missing.get('count')}")

            many = server.enqueue("find", {"strategy": {"engine": "css", "value": "button"}})
            click_many = server.enqueue("click", {"strategy": {"engine": "css", "value": "button"}})
            check(
                "歧义不猜（click 报错）",
                many.get("count", 0) > 1 and click_many.get("ok") is False,
                f"count={many.get('count')} click_error={click_many.get('error')}",
            )

            # 5) 另外两种引擎也翻得动（库里没用，但协议要支持）
            xpath = server.enqueue(
                "find", {"strategy": {"engine": "xpath", "value": "//button[@id='login-btn']"}}
            )
            check("find · xpath", xpath.get("id") == "login-btn", f"id={xpath.get('id')}")
            label_hit = server.enqueue(
                "find", {"strategy": {"engine": "label", "value": "用户名"}}
            )
            check(
                "find · label",
                label_hit.get("tag") == "input" and label_hit.get("id") == "username",
                f"tag={label_hit.get('tag')} id={label_hit.get('id')}",
            )
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()

    return report()


if __name__ == "__main__":
    raise SystemExit(main())
