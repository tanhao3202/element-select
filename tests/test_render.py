"""Unit tests for parameter rendering (DESIGN.md §5.2)."""

from __future__ import annotations

import pytest

from elementrpa.core.errors import MissingParam
from elementrpa.core.models import Engine, MatchMode, ParamSpec, Strategy, Target
from elementrpa.core.render import (
    placeholders_in,
    render_target,
    render_text,
    target_placeholders,
    undeclared_params,
)


def _target(**overrides) -> Target:
    base = {
        "id": "tgt_x",
        "name": "订单行",
        "kind": "browser",
        "strategies": [
            Strategy(
                engine=Engine.XPATH,
                value="//tr[td[1][normalize-space()='{{order_no}}']]//button",
            )
        ],
    }
    base.update(overrides)
    return Target(**base)


def test_render_text_substitutes() -> None:
    assert render_text("订单-{{no}}-完成", {"no": "A1"}) == "订单-A1-完成"


def test_render_text_fallback_syntax() -> None:
    assert render_text("值={{missing|未设置}}", {}) == "值=未设置"


def test_render_target_injects_into_nested_values() -> None:
    target = Target(
        id="tgt_y",
        name="按钮",
        kind="browser",
        strategies=[
            Strategy(
                engine=Engine.ROLE,
                value={"role": "button", "name": "删除-{{suffix}}"},
            )
        ],
    )
    rendered = render_target(target, {"suffix": "第2行"})
    assert rendered.strategies[0].value["name"] == "删除-第2行"
    # original untouched
    assert target.strategies[0].value["name"] == "删除-{{suffix}}"


def test_render_target_uses_declared_default() -> None:
    target = _target(
        params=[ParamSpec(name="order_no", default="SO-DEFAULT", required=False)]
    )
    rendered = render_target(target)
    assert "SO-DEFAULT" in str(rendered.strategies[0].value)


def test_render_target_missing_param_raises() -> None:
    with pytest.raises(MissingParam) as info:
        render_target(_target())
    assert info.value.missing == ["order_no"]
    assert "order_no" in str(info.value)


def test_render_target_without_placeholders_is_noop() -> None:
    target = Target(
        id="tgt_z",
        name="静态",
        kind="browser",
        strategies=[Strategy(engine=Engine.CSS, value="#login-btn")],
    )
    assert render_target(target) is target


def test_placeholders_and_undeclared() -> None:
    target = _target(params=[ParamSpec(name="order_no")])
    assert target_placeholders(target) == {"order_no"}
    assert undeclared_params(target) == []

    target2 = _target()
    assert undeclared_params(target2) == ["order_no"]


def test_placeholders_in_nested_payload() -> None:
    payload = {"a": "{{x}}", "b": ["{{y}}", "static"], "c": 3}
    assert placeholders_in(payload) == {"x", "y"}


def test_match_mode_defaults_to_none() -> None:
    assert Strategy(engine=Engine.TEXT, value="登录").match is None
    assert Strategy(engine=Engine.TEXT, value="登录", match="regex").match is MatchMode.REGEX


def test_multiple_parameters_render_independently() -> None:
    target = Target(
        id="tgt_multi",
        name="按客户与状态",
        kind="browser",
        params=[ParamSpec(name="customer"), ParamSpec(name="status")],
        strategies=[
            Strategy(
                engine=Engine.XPATH,
                value="//tr[td[2][normalize-space()='{{customer}}'] and "
                "td[3][normalize-space()='{{status}}']]",
            )
        ],
    )
    rendered = render_target(target, {"customer": "苏州乙公司", "status": "待处理"})
    value = rendered.strategies[0].value
    assert "苏州乙公司" in value
    assert "待处理" in value
    assert "{{" not in value


def test_multiple_parameters_report_all_missing() -> None:
    target = Target(
        id="tgt_multi2",
        name="多参数",
        kind="browser",
        strategies=[
            Strategy(engine=Engine.XPATH, value="//a[@x='{{one}}'][@y='{{two}}']"),
        ],
    )
    with pytest.raises(MissingParam) as info:
        render_target(target, {"one": "1"})
    assert info.value.missing == ["two"]


def test_xpath_quote_in_value_is_escaped() -> None:
    target = _target()
    rendered = render_target(target, {"order_no": "O'Brien"})
    value = rendered.strategies[0].value
    # 单引号值改用双引号字面量，XPath 仍然合法
    assert '"O\'Brien"' in value
    assert "'O'Brien'" not in value


def test_xpath_value_with_both_quotes_uses_concat() -> None:
    target = _target()
    rendered = render_target(target, {"order_no": "a'b\"c"})
    value = rendered.strategies[0].value
    assert "concat(" in value


def test_xpath_literal_variants() -> None:
    from elementrpa.core.render import xpath_literal

    assert xpath_literal("abc") == "'abc'"
    assert xpath_literal('a"b') == "'a\"b'"
    assert xpath_literal("a'b") == '"a\'b"'
    assert xpath_literal("a'b\"c") == """concat('a', "'", 'b"c')"""
