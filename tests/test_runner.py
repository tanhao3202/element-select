"""Flow runner: ordering, retries, evidence and abort (DESIGN.md §16.4).

The runner talks to the facade only, so these tests drive it with a recorder —
no browser, no desktop, no screen. What is being verified is the *policy*:
which step ran, how many attempts, what got written into the report, and that a
failure stops the flow instead of stepping on a broken UI.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from elementrpa.core.errors import LocateTimeout
from elementrpa.core.flows import Flow
from elementrpa.core.runner import FlowRunner

BUTTON = "browser/poc/login/登录按钮"


class FakeSession:
    """Records facade calls and replays canned results / failures."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.failures: dict[str, int] = {}
        self.read_value = "SO-20261130-7"

    def _maybe_fail(self, name: str) -> None:
        remaining = self.failures.get(name, 0)
        if remaining:
            self.failures[name] = remaining - 1
            raise LocateTimeout(name, ["0 命中"], 0.01)

    def goto(self, url: str) -> None:
        self.calls.append(("goto", url))

    def click(self, target: str, **kwargs: Any) -> Any:
        self.calls.append(("click", target))
        self._maybe_fail("click")
        from elementrpa.core.result import ActionResult

        return ActionResult(
            action="click",
            target=target,
            engine="css",
            strategy_index=0,
            matched=1,
            elapsed_ms=1.0,
        )

    def input(self, target: str, text: str, **kwargs: Any) -> Any:
        self.calls.append(("input", (target, text)))
        return None

    def read(self, target: str, **kwargs: Any) -> str:
        self.calls.append(("read", target))
        return self.read_value

    def count(self, target: str, **kwargs: Any) -> int:
        self.calls.append(("count", target))
        return 3

    def wait(self, target: str, **kwargs: Any) -> None:
        self.calls.append(("wait", (target, kwargs.get("state"))))

    def assert_that(self, target: str, condition: str, **kwargs: Any) -> None:
        self.calls.append(("assert_that", (target, condition, kwargs.get("value"))))

    def screenshot(self, target: str, **kwargs: Any) -> bytes:
        self.calls.append(("screenshot", target))
        return b"PNG"

    def scroll(self, target: str, amount: int = 500) -> None:
        self.calls.append(("scroll", (target, amount)))


def _flow(steps: list[dict], **overrides) -> Flow:
    data = {"name": "演示", "steps": steps}
    data.update(overrides)
    return Flow.model_validate(data)


@pytest.fixture()
def session() -> FakeSession:
    return FakeSession()


@pytest.fixture()
def runner(session: FakeSession, tmp_path: Path) -> FlowRunner:
    return FlowRunner(
        session,  # type: ignore[arg-type]
        report_dir=tmp_path / "reports",
        screenshot=lambda target: b"STEP-PNG",
    )


# ------------------------------------------------------------------- happy path


def test_steps_run_in_order_and_are_reported(
    runner: FlowRunner, session: FakeSession, tmp_path: Path
) -> None:
    flow = _flow(
        [
            {"action": "goto", "url": "https://example.com"},
            {"action": "click", "target": BUTTON},
            {"action": "read", "target": BUTTON, "id": "order"},
            {"action": "sleep", "ms": 1},
        ]
    )
    result = runner.run(flow)

    assert result.ok is True
    assert [step.status for step in result.steps] == ["ok", "ok", "ok", "ok"]
    assert [name for name, _ in session.calls] == ["goto", "click", "read"]
    assert result.steps[1].engine == "css"
    assert result.steps[1].matched == 1
    assert result.steps[2].text == "SO-20261130-7"


def test_report_is_written_next_to_the_run(
    runner: FlowRunner, tmp_path: Path
) -> None:
    result = runner.run(_flow([{"action": "goto", "url": "https://a"}]))

    assert result.report_path is not None
    payload = json.loads(Path(result.report_path).read_text(encoding="utf-8"))
    assert payload["flow"] == "演示"
    assert payload["status"] == "ok"
    assert payload["steps"][0]["action"] == "goto"
    assert "elapsed_ms" in payload


# ------------------------------------------------------------- step数据流


def test_step_output_is_available_to_later_steps(
    runner: FlowRunner, session: FakeSession
) -> None:
    flow = _flow(
        [
            {"action": "read", "target": BUTTON, "id": "order"},
            {"action": "input", "target": BUTTON, "text": "SO-{{steps.order.text}}"},
            {"action": "count", "target": BUTTON, "id": "rows"},
            {
                "action": "assert_that",
                "target": BUTTON,
                "condition": "count",
                "value": "{{steps.rows.matched}}",
            },
        ]
    )
    result = runner.run(flow, variables={})

    assert result.ok is True
    assert session.calls[1] == ("input", (BUTTON, "SO-SO-20261130-7"))
    assert session.calls[3][1][2] == 3  # int survives the whole-placeholder render


def test_vars_can_be_overridden_at_run_time(
    runner: FlowRunner, session: FakeSession
) -> None:
    flow = _flow(
        [{"action": "input", "target": BUTTON, "text": "{{vars.user}}"}],
        vars={"user": "default"},
    )
    runner.run(flow, variables={"user": "override"})
    assert session.calls[0] == ("input", (BUTTON, "override"))


# ------------------------------------------------------------------- failures


def test_failure_stops_the_flow_and_marks_the_rest_skipped(
    runner: FlowRunner, session: FakeSession
) -> None:
    session.failures["click"] = 1
    flow = _flow(
        [
            {"action": "goto", "url": "https://a"},
            {"action": "click", "target": BUTTON},
            {"action": "click", "target": BUTTON},
        ]
    )
    result = runner.run(flow)

    assert result.ok is False
    assert [step.status for step in result.steps] == ["ok", "failed", "skipped"]
    assert result.steps[1].error is not None
    assert "LocateTimeout" in result.steps[1].error
    assert len([name for name, _ in session.calls if name == "click"]) == 1


def test_failure_screenshot_is_saved_and_referenced(
    runner: FlowRunner, session: FakeSession
) -> None:
    session.failures["click"] = 1
    result = runner.run(_flow([{"action": "click", "target": BUTTON, "id": "press"}]))

    shot = result.steps[0].screenshot
    assert shot is not None
    assert Path(shot).read_bytes() == b"STEP-PNG"
    assert Path(shot).name == "step-1_press.png"


def test_screenshot_errors_do_not_mask_the_step_failure(
    tmp_path: Path, session: FakeSession
) -> None:
    def broken(target: Any) -> bytes:
        raise RuntimeError("no screen")

    session.failures["click"] = 1
    runner = FlowRunner(
        session,  # type: ignore[arg-type]
        report_dir=tmp_path / "reports",
        screenshot=broken,
    )
    result = runner.run(_flow([{"action": "click", "target": BUTTON}]))

    assert result.steps[0].status == "failed"
    assert result.steps[0].screenshot is None
    assert "LocateTimeout" in (result.steps[0].error or "")


# --------------------------------------------------------------------- retries


def test_retry_succeeds_within_the_budget(
    runner: FlowRunner, session: FakeSession
) -> None:
    session.failures["click"] = 1
    flow = _flow(
        [{"action": "click", "target": BUTTON, "retry": {"times": 1, "interval_ms": 0}}]
    )
    result = runner.run(flow)

    assert result.ok is True
    assert result.steps[0].attempts == 2


def test_retry_exhaustion_reports_every_attempt(
    runner: FlowRunner, session: FakeSession
) -> None:
    session.failures["click"] = 5
    flow = _flow(
        [{"action": "click", "target": BUTTON, "retry": {"times": 2, "interval_ms": 0}}]
    )
    result = runner.run(flow)

    assert result.steps[0].status == "failed"
    assert result.steps[0].attempts == 3


def test_flow_defaults_apply_when_the_step_is_silent(
    runner: FlowRunner, session: FakeSession
) -> None:
    session.failures["click"] = 1
    flow = _flow(
        [{"action": "click", "target": BUTTON}],
        defaults={"retry": {"times": 1, "interval_ms": 0}},
    )
    assert runner.run(flow).ok is True


# ------------------------------------------------------------------ dispatch


def test_dispatch_passes_the_step_options(
    runner: FlowRunner, session: FakeSession
) -> None:
    flow = _flow(
        [
            {"action": "wait", "target": BUTTON, "state": "disappear"},
            {"action": "scroll", "target": BUTTON, "amount": 120},
            {"action": "screenshot", "target": BUTTON},
        ]
    )
    runner.run(flow)

    assert session.calls[0] == ("wait", (BUTTON, "disappear"))
    assert session.calls[1] == ("scroll", (BUTTON, 120))
    assert session.calls[2] == ("screenshot", BUTTON)


def test_timeout_default_is_forwarded(
    runner: FlowRunner, session: FakeSession
) -> None:
    seen: dict[str, Any] = {}

    def click(target: str, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return None

    session.click = click  # type: ignore[assignment]
    flow = _flow([{"action": "click", "target": BUTTON}], defaults={"timeout_ms": 1234})
    runner.run(flow)

    assert seen["timeout_ms"] == 1234


def test_unknown_reference_fails_during_rendering(
    runner: FlowRunner, session: FakeSession
) -> None:
    from elementrpa.core.errors import FlowInvalid

    flow = _flow([{"action": "input", "target": BUTTON, "text": "{{vars.missing}}"}])
    with pytest.raises(FlowInvalid):
        runner.run(flow)


# ----------------------------------------------------------------- batch runs


def _table(*rows: dict[str, str], columns: list[str] | None = None):
    from elementrpa.core.data import DataRow, DataTable

    names = columns or sorted(rows[0]) if rows else (columns or [])
    return DataTable(
        columns=list(names),
        rows=[
            DataRow(index=index, values=values)
            for index, values in enumerate(rows, start=1)
        ],
    )


def test_batch_runs_once_per_row(
    runner: FlowRunner, session: FakeSession
) -> None:
    flow = _flow([{"action": "input", "target": BUTTON, "text": "{{vars.order}}"}])
    result = runner.run_batch(flow, _table({"order": "A"}, {"order": "B"}))

    assert result.ok is True
    assert [row.index for row in result.rows] == [1, 2]
    assert session.calls == [("input", (BUTTON, "A")), ("input", (BUTTON, "B"))]


def test_batch_report_uses_the_rows_shape(
    runner: FlowRunner, tmp_path: Path
) -> None:
    flow = _flow([{"action": "count", "target": BUTTON}])
    result = runner.run_batch(flow, _table({"a": "1"}))

    payload = json.loads(Path(result.report_path).read_text(encoding="utf-8"))
    assert payload["rows"][0]["vars"] == {"a": "1"}
    assert payload["rows"][0]["steps"][0]["matched"] == 3
    assert result.html_path is not None and result.html_path.is_file()


def test_batch_stops_at_the_first_failed_row(
    runner: FlowRunner, session: FakeSession
) -> None:
    session.failures["click"] = 5
    flow = _flow([{"action": "click", "target": BUTTON, "retry": {"times": 0}}])
    result = runner.run_batch(flow, _table({"a": "1"}, {"a": "2"}, {"a": "3"}))

    assert result.ok is False
    assert len(result.rows) == 1, "later rows must not run after a failure"


def test_batch_checks_columns_before_running_anything(
    runner: FlowRunner, session: FakeSession
) -> None:
    from elementrpa.core.errors import FlowInvalid

    flow = _flow([{"action": "input", "target": BUTTON, "text": "{{vars.order}}"}])
    with pytest.raises(FlowInvalid, match="order"):
        runner.run_batch(flow, _table({"other": "x"}))
    assert session.calls == []


def test_batch_var_defaults_satisfy_a_missing_column(
    runner: FlowRunner, session: FakeSession
) -> None:
    flow = _flow(
        [{"action": "input", "target": BUTTON, "text": "{{vars.order}}"}],
        vars={"order": "fallback"},
    )
    runner.run_batch(flow, _table({"other": "x"}))
    assert session.calls == [("input", (BUTTON, "fallback"))]


def test_batch_screenshots_carry_the_row_prefix(
    runner: FlowRunner, session: FakeSession
) -> None:
    session.failures["click"] = 5
    flow = _flow([{"action": "click", "target": BUTTON, "id": "press"}])
    result = runner.run_batch(flow, _table({"a": "1"}))

    shot = result.rows[0].result.steps[0].screenshot
    assert shot is not None
    assert Path(shot).name == "row1_step-1_press.png"


def test_single_run_writes_html_next_to_json(
    runner: FlowRunner, tmp_path: Path
) -> None:
    result = runner.run(_flow([{"action": "goto", "url": "https://a"}]))

    assert result.report_path is not None and result.report_path.is_file()
    assert result.html_path is not None and result.html_path.is_file()
    assert result.html_path.suffix == ".html"



def test_retry_waits_follow_the_backoff_curve(
    runner: FlowRunner, session: FakeSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from elementrpa.core import runner as runner_mod

    sleeps: list[float] = []
    monkeypatch.setattr(runner_mod.time, "sleep", lambda seconds: sleeps.append(seconds))

    session.failures["click"] = 5
    flow = _flow(
        [
            {
                "action": "click",
                "target": BUTTON,
                "retry": {"times": 2, "interval_ms": 100, "backoff": "exponential"},
            }
        ]
    )
    result = runner.run(flow)

    assert result.steps[0].status == "failed"
    assert sleeps == [0.1, 0.2]
