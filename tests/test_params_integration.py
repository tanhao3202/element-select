"""Integration tests: parameterised locators against a live Chrome.

Requires the CDP debugging Chrome (poc/browser_poc/start_chrome_debug.bat).
"""

from __future__ import annotations

import urllib.request
from pathlib import Path

import pytest

from elementrpa import RPA
from elementrpa.core.errors import MissingParam
from elementrpa.core.models import Engine, MatchMode, Strategy, Target

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DYNAMIC_PAGE = PROJECT_ROOT / "poc" / "browser_poc" / "dynamic_page.html"

EDIT_BUTTON = "browser/poc/orders/订单行-编辑按钮"
ROW_STATUS = "browser/poc/orders/订单行-状态"
BY_CUSTOMER = "browser/poc/orders/订单行-按客户与状态"
WILDCARD = "browser/poc/orders/客户-通配匹配"


def _cdp_available() -> bool:
    try:
        urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=1)
        return True
    except OSError:
        return False


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _cdp_available(), reason="Chrome CDP 9222 not running"),
]


@pytest.fixture()
def rpa():
    """RPA session on the dynamic page (fresh server-side state each test)."""
    with RPA(PROJECT_ROOT) as session:
        session.goto(DYNAMIC_PAGE.as_uri())
        yield session


def test_click_row_by_parameter(rpa: RPA) -> None:
    order_no = "SO-20261129-002"
    assert rpa.read(ROW_STATUS, params={"order_no": order_no}) == "待处理"

    result = rpa.click(EDIT_BUTTON, params={"order_no": order_no})
    assert result.matched == 1
    assert result.engine == "xpath"
    assert rpa.read(ROW_STATUS, params={"order_no": order_no}) == "已编辑"

    # neighbouring rows untouched
    assert rpa.read(ROW_STATUS, params={"order_no": "SO-20261129-001"}) == "待处理"


def test_loop_over_dynamic_values(rpa: RPA) -> None:
    orders = ["SO-20261129-001", "SO-20261129-003", "SO-20261130-004"]
    for order_no in orders:
        rpa.click(EDIT_BUTTON, params={"order_no": order_no})
        assert rpa.read(ROW_STATUS, params={"order_no": order_no}) == "已编辑"


def test_missing_parameter_is_reported(rpa: RPA) -> None:
    with pytest.raises(MissingParam) as info:
        rpa.click(EDIT_BUTTON)
    assert "order_no" in str(info.value)


def test_bound_target_reuse(rpa: RPA) -> None:
    bound = rpa.target(EDIT_BUTTON, order_no="SO-20261129-003")
    rpa.click(bound)
    assert rpa.read(ROW_STATUS, params={"order_no": "SO-20261129-003"}) == "已编辑"


def test_text_glob_match(rpa: RPA) -> None:
    target = Target(
        id="tgt_tmp_glob",
        name="订单号-模糊",
        kind="browser",
        strategies=[
            Strategy(engine=Engine.TEXT, value="SO-*-003", match=MatchMode.GLOB),
        ],
    )
    result = rpa.click(target, timeout_ms=3000)
    assert result.matched == 1


def test_text_regex_match(rpa: RPA) -> None:
    target = Target(
        id="tgt_tmp_regex",
        name="客户-正则",
        kind="browser",
        expect="many",
        strategies=[
            Strategy(engine=Engine.TEXT, value=r"^SO-2026112\d-00[12]$", match=MatchMode.REGEX),
        ],
    )
    rows = rpa.query(target, timeout_ms=3000)
    assert rows.count() == 2


def test_text_exact_avoids_substring_hit(rpa: RPA) -> None:
    """`待处理` must not match `已编辑`-style accidental substrings."""
    target = Target(
        id="tgt_tmp_exact",
        name="状态-精确",
        kind="browser",
        expect="many",
        strategies=[
            Strategy(engine=Engine.TEXT, value="待处理", match=MatchMode.EXACT),
        ],
    )
    rows = rpa.query(target, timeout_ms=3000)
    assert rows.count() == 4


def test_two_parameters_in_one_target(rpa: RPA) -> None:
    order_no = rpa.read(
        BY_CUSTOMER, params={"customer": "苏州乙公司", "status": "待处理"}
    )
    assert order_no == "SO-20261129-002"


def test_two_parameters_missing_one_reports_it(rpa: RPA) -> None:
    with pytest.raises(MissingParam) as info:
        rpa.read(BY_CUSTOMER, params={"customer": "苏州乙公司"})
    assert info.value.missing == ["status"]


def test_library_glob_wildcard(rpa: RPA) -> None:
    companies = rpa.query(WILDCARD, timeout_ms=3000)
    assert companies.count() == 4
    assert all(name.endswith("公司") for name in companies.texts())


def test_xpath_quote_value_escaping(rpa: RPA) -> None:
    """A value with a quote must not break the XPath expression."""
    target = Target(
        id="tgt_tmp_quote",
        name="引号值",
        kind="browser",
        strategies=[
            Strategy(engine=Engine.XPATH, value="//td[normalize-space()='{{v}}']"),
        ],
    )
    with pytest.raises(Exception) as info:
        rpa.read(target, params={"v": "O'Brien"}, timeout_ms=1500)
    # 关键断言：报的是"没找到"，而不是"XPath 语法错误"
    assert "invalid selector" not in str(info.value).lower()


def test_object_access_and_bind(rpa: RPA) -> None:
    """Object API: rpa.elements / rpa.el with bound parameters."""
    # 名称含 "-" 时用下标访问（Python 标识符不允许连字符）
    edit = rpa.elements.browser.poc.orders["订单行-编辑按钮"]
    assert edit.name == "订单行-编辑按钮"

    edit.bind(order_no="SO-20261129-001").click()
    assert (
        rpa.read(
            "browser/poc/orders/订单行-状态", params={"order_no": "SO-20261129-001"}
        )
        == "已编辑"
    )
