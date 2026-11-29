"""Unit tests for core models (DESIGN.md §1~§4)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from elementrpa.core.models import Engine, Expect, Kind, Strategy, Target


def test_minimal_target_defaults() -> None:
    target = Target(id="tgt_1", name="按钮", kind=Kind.BROWSER)
    assert target.expect is Expect.ONE
    assert target.strategies == []
    assert target.tags == []


def test_kind_from_string_value() -> None:
    target = Target(id="tgt_1", name="按钮", kind="desktop")
    assert target.kind is Kind.DESKTOP


def test_image_strategy_requires_ref() -> None:
    with pytest.raises(ValidationError):
        Strategy(engine=Engine.IMAGE, value="x.png")


def test_generic_strategy_requires_value() -> None:
    with pytest.raises(ValidationError):
        Strategy(engine=Engine.CSS)


def test_role_strategy_accepts_dict_value() -> None:
    strategy = Strategy(engine=Engine.ROLE, value={"role": "button", "name": "登录"})
    assert strategy.engine is Engine.ROLE
    assert strategy.value["name"] == "登录"


def test_strategy_summary() -> None:
    target = Target(
        id="tgt_1",
        name="登录按钮",
        kind=Kind.BROWSER,
        strategies=[
            Strategy(engine=Engine.ROLE, value={"role": "button", "name": "登录"}),
            Strategy(engine=Engine.IMAGE, ref="tgt_42"),
        ],
    )
    summary = target.strategy_summary
    assert summary[0].startswith("role:")
    assert summary[1] == "image:tgt_42"
