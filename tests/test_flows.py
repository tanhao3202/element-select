"""Flow model, loading and rendering (DESIGN.md §16).

Flows are validated as a whole before anything runs: a broken reference on step
4 must fail at load time, not after step 1 already clicked something.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from elementrpa.core.errors import FlowInvalid
from elementrpa.core.flows import (
    Flow,
    FlowLibrary,
    FlowStep,
    StepAction,
    lookup,
    placeholders_of,
    render_flow_value,
)
from elementrpa.library.library import ElementLibrary

BUTTON = "browser/poc/login/登录按钮"


def _flow(**overrides) -> dict:
    data = {
        "name": "演示",
        "steps": [{"action": "goto", "url": "https://example.com"}],
    }
    data.update(overrides)
    return data


@pytest.fixture()
def flows(tmp_path: Path, project_root: Path) -> FlowLibrary:
    """Flow library over a temp dir, backed by the real element library."""
    root = tmp_path / "flows"
    root.mkdir()
    return FlowLibrary(root, library=ElementLibrary(project_root / "library"))


# --------------------------------------------------------------------- schema


def test_step_ids_default_to_their_position() -> None:
    flow = Flow.model_validate(
        _flow(
            steps=[
                {"action": "goto", "url": "https://a"},
                {"action": "click", "target": BUTTON},
            ]
        )
    )
    assert [step.id for step in flow.steps] == ["step_1", "step_2"]


def test_save_as_becomes_the_reference_key() -> None:
    flow = Flow.model_validate(
        _flow(
            steps=[
                {"action": "read", "target": BUTTON, "id": "read_order", "save_as": "order"},
            ]
        )
    )
    assert flow.keys() == ["order"]
    assert flow.steps[0].key == "order"


@pytest.mark.parametrize(
    ("step", "message"),
    [
        ({"action": "click"}, "需要 target"),
        ({"action": "input", "target": BUTTON}, "需要 text"),
        ({"action": "goto"}, "需要 url"),
        ({"action": "assert_that", "target": BUTTON}, "需要 condition"),
    ],
)
def test_missing_required_fields_are_rejected(step: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Flow.model_validate(_flow(steps=[step]))


def test_unknown_action_is_rejected() -> None:
    with pytest.raises(ValueError, match="action"):
        Flow.model_validate(_flow(steps=[{"action": "teleport", "target": BUTTON}]))


def test_duplicate_step_id_is_rejected() -> None:
    with pytest.raises(ValueError, match="id 重复"):
        Flow.model_validate(
            _flow(
                steps=[
                    {"action": "click", "target": BUTTON, "id": "a"},
                    {"action": "click", "target": BUTTON, "id": "a"},
                ]
            )
        )


def test_duplicate_reference_key_is_rejected() -> None:
    with pytest.raises(ValueError, match="引用名重复"):
        Flow.model_validate(
            _flow(
                steps=[
                    {"action": "read", "target": BUTTON, "id": "a", "save_as": "x"},
                    {"action": "read", "target": BUTTON, "id": "b", "save_as": "x"},
                ]
            )
        )


def test_forward_reference_is_rejected() -> None:
    with pytest.raises(ValueError, match="尚未出现"):
        Flow.model_validate(
            _flow(
                steps=[
                    {"action": "click", "target": BUTTON, "text": "{{steps.later.text}}"},
                    {"action": "read", "target": BUTTON, "id": "later"},
                ]
            )
        )


def test_backward_reference_is_allowed() -> None:
    flow = Flow.model_validate(
        _flow(
            steps=[
                {"action": "read", "target": BUTTON, "id": "order"},
                {"action": "input", "target": BUTTON, "text": "{{steps.order.text}}"},
            ]
        )
    )
    assert flow.keys() == ["order", "step_2"]


def test_typos_in_the_yaml_are_rejected() -> None:
    with pytest.raises(ValueError, match="extra"):
        Flow.model_validate(_flow(steps=[{"action": "goto", "url": "https://a", "url2": "x"}]))


# --------------------------------------------------------------------- render


def test_render_walks_vars_and_step_outputs() -> None:
    context = {"vars": {"prefix": "SO-"}, "steps": {"order": {"text": "1234"}}}
    assert render_flow_value("{{vars.prefix}}{{steps.order.text}}", context) == "SO-1234"


def test_render_handles_nested_payloads() -> None:
    context = {"vars": {"user": "demo"}, "steps": {}}
    rendered = render_flow_value({"a": ["{{vars.user}}"], "b": 1}, context)
    assert rendered == {"a": ["demo"], "b": 1}


def test_render_raises_for_an_unknown_reference() -> None:
    with pytest.raises(FlowInvalid, match="引用不存在.*steps.nope"):
        render_flow_value("{{steps.nope.text}}", {"vars": {}, "steps": {}})


def test_lookup_reports_what_is_available() -> None:
    with pytest.raises(FlowInvalid, match="vars 里只有：prefix"):
        lookup({"vars": {"prefix": "SO-"}, "steps": {}}, "vars.missing")


def test_placeholders_are_collected_from_every_field() -> None:
    step = FlowStep.model_validate(
        {
            "action": "input",
            "target": BUTTON,
            "text": "{{vars.a}}",
            "params": {"q": "{{steps.b.text}}"},
        }
    )
    assert step.action is StepAction.INPUT
    assert placeholders_of(step.text) | placeholders_of(step.params) == {
        "vars.a",
        "steps.b.text",
    }


# --------------------------------------------------------------------- loader


def test_get_loads_and_resolves_targets(flows: FlowLibrary) -> None:
    flows.save(
        Flow.model_validate(
            _flow(steps=[{"action": "click", "target": BUTTON, "id": "press"}])
        )
    )
    loaded = flows.get("演示")
    assert loaded.steps[0].id == "press"
    assert loaded.steps[0].target == BUTTON


def test_get_reports_an_unknown_flow_with_the_known_names(flows: FlowLibrary) -> None:
    flows.save(Flow.model_validate(_flow()))
    with pytest.raises(FlowInvalid, match="已有流程：演示"):
        flows.get("不存在")


def test_dangling_target_is_caught_at_load_time(flows: FlowLibrary) -> None:
    flows.save(
        Flow.model_validate(
            _flow(steps=[{"action": "click", "target": "browser/poc/login/不存在"}])
        )
    )
    with pytest.raises(FlowInvalid, match="引用了不存在的元素"):
        flows.get("演示")


def test_audit_collects_every_broken_flow(flows: FlowLibrary) -> None:
    flows.save(Flow.model_validate(_flow()))
    (flows.root / "坏流程.yaml").write_text("name: 坏流程\nsteps: []\n", encoding="utf-8")

    problems = flows.audit()
    assert len(problems) == 1
    assert problems[0].startswith("坏流程:")


def test_save_round_trips_through_yaml(flows: FlowLibrary) -> None:
    flow = Flow.model_validate(
        _flow(
            vars={"user": "demo"},
            steps=[
                {"action": "input", "target": BUTTON, "text": "{{vars.user}}"},
            ],
        )
    )
    path = flows.save(flow)
    text = path.read_text(encoding="utf-8")
    assert "action: input" in text
    assert "vars:" in text
    assert flows.get("演示").steps[0].text == "{{vars.user}}"


# ------------------------------------------------------------------ retries


def test_retry_backoff_curves() -> None:
    from elementrpa.core.flows import RetrySpec

    flat = RetrySpec(interval_ms=100, backoff="none")
    assert [flat.delay_ms(n) for n in (1, 2, 3)] == [100, 100, 100]

    linear = RetrySpec(interval_ms=100, backoff="linear")
    assert [linear.delay_ms(n) for n in (1, 2, 3)] == [100, 200, 300]

    exponential = RetrySpec(interval_ms=100, backoff="exponential")
    assert [exponential.delay_ms(n) for n in (1, 2, 3, 4)] == [100, 200, 400, 800]


def test_retry_delay_is_capped_by_max_interval() -> None:
    from elementrpa.core.flows import RetrySpec

    capped = RetrySpec(interval_ms=100, backoff="exponential", max_interval_ms=300)
    assert [capped.delay_ms(n) for n in (1, 2, 3, 4)] == [100, 200, 300, 300]


def test_unknown_backoff_is_rejected() -> None:
    from elementrpa.core.flows import RetrySpec

    with pytest.raises(ValueError, match="backoff"):
        RetrySpec(backoff="jitter")
