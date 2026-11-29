"""Browser quickstart: element library + action layer in one script.

Run:
    poc/browser_poc/start_chrome_debug.bat      # once, starts Chrome with CDP
    uv run python examples/browser_quickstart.py
"""

from __future__ import annotations

from pathlib import Path

from elementrpa import RPA

ROOT = Path(__file__).resolve().parents[1]
TEST_PAGE = ROOT / "poc" / "browser_poc" / "test_page.html"


def main() -> None:
    with RPA(ROOT) as rpa:
        rpa.goto(TEST_PAGE.as_uri())

        result = rpa.click("browser/poc/login/登录按钮")
        print(
            f"click  -> engine={result.engine}, strategy=#{result.strategy_index}, "
            f"matched={result.matched}, {result.elapsed_ms}ms"
        )

        rpa.input("browser/poc/login/用户名输入框", "hello elementrpa")
        print("input  ->", rpa.read("browser/poc/login/用户名输入框"))
        print("counter->", rpa.read("browser/poc/login/点击次数"))

        rows = rpa.query("browser/poc/tasks/处理按钮")
        print(f"query  -> {rows.count()} pending rows: {rows.texts()}")

        # Destructive loop: reverse order keeps lower indices stable (§5.1)
        for handle in rows.iter(mutation_safe=True):
            rpa.click(handle)
            print(f"  processed one, left: {rows.count()}")
        print("left   ->", rows.count())

        # Object-style access (DESIGN.md §9.2.2): 元素库.分组.元素
        login = rpa.elements.browser.poc.login.登录按钮
        print("object ->", login.name, "| strategies:", len(login.strategies))
        login.click()
        print("counter->", rpa.elements.browser.poc.login.点击次数.read())


if __name__ == "__main__":
    main()
