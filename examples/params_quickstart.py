"""Parameterised elements quickstart: one element, many rows.

Prerequisites:
    poc/browser_poc/start_chrome_debug.bat     # CDP Chrome on 9222

Run:
    uv run python examples/params_quickstart.py
"""

from __future__ import annotations

from pathlib import Path

from elementrpa import RPA

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "poc" / "browser_poc" / "dynamic_page.html"

EDIT = "browser/poc/orders/订单行-编辑按钮"
STATUS = "browser/poc/orders/订单行-状态"


def main() -> None:
    # 真实场景里这份数据来自 Excel / 数据库 / 上一步的读取结果
    todo = ["SO-20261129-001", "SO-20261129-003", "SO-20261130-004"]

    with RPA(ROOT) as rpa:
        rpa.goto(PAGE.as_uri())

        for order_no in todo:
            before = rpa.read(STATUS, params={"order_no": order_no})
            result = rpa.click(EDIT, params={"order_no": order_no})
            after = rpa.read(STATUS, params={"order_no": order_no})
            print(
                f"{order_no}: {before} -> {after} "
                f"(engine={result.engine}, matched={result.matched})"
            )

        # 绑定一次、复用多次（同一行连续操作时更划算）
        bound = rpa.target(STATUS, order_no="SO-20261129-002")
        print("未处理行 SO-20261129-002 当前状态:", rpa.read(bound))

        # 对象式调用：元素库.分组.元素 → 带动作的代理对象（DESIGN.md §9.2.2）
        edit = rpa.elements.browser.poc.orders["订单行-编辑按钮"]
        edit.bind(order_no="SO-20261129-002").click()
        print("对象调用后状态:", rpa.read(bound))


if __name__ == "__main__":
    main()
