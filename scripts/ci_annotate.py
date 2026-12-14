"""CI 失败注解：把 junit 里的失败用例转成 GitHub check-run 注解。

公开仓库的 actions 日志下载需要认证；``::error`` 注解可以通过 checks API
匿名读取，因此失败原因用注解表达（PROD-05 的「失败产物含日志」）。
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def main(argv: list[str]) -> int:
    report = Path(argv[1] if len(argv) > 1 else "reports/junit.xml")
    if not report.is_file():
        print("::error::junit report missing")
        return 0
    for case in ET.parse(report).iter("testcase"):
        node = case.find("failure")
        if node is None:
            node = case.find("error")
        if node is None:
            continue
        message = (node.get("message") or node.text or "").strip()
        first = message.splitlines()[0] if message else "failed"
        name = f"{case.get('classname', '')}.{case.get('name', '')}"
        print(f"::error title={name}::{first[:300]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
