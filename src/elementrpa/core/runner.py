"""Flow runner: execute steps, keep evidence, stop on failure (DESIGN.md §16.4).

The runner is deliberately dumb about *what* a step means: it renders the step's
fields, calls the matching facade method, and records what happened. All the
kind-specific behaviour (browser vs desktop vs image) stays in the drivers, so a
flow reads the same no matter which library the elements come from.

Example:
    >>> result = FlowRunner(rpa).run(flow, variables={"user": "demo"})
    >>> result.ok, [step.status for step in result.steps]
    (True, ['ok', 'ok', 'ok'])
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elementrpa.core.data import DataTable, check_columns
from elementrpa.core.errors import ElementRPAError
from elementrpa.core.flows import (
    Flow,
    FlowStep,
    StepAction,
    flow_var_names,
    render_flow_value,
    step_placeholders,
)
from elementrpa.core.report import write_report as write_reports

if TYPE_CHECKING:  # pragma: no cover - typing only
    from elementrpa.actions.api import RPA

#: Default directory for reports and failure screenshots.
DEFAULT_REPORT_DIR = "reports"

#: How many characters of a read value go into the report (log hygiene).
TEXT_PREVIEW = 200


@dataclass
class StepResult:
    """Outcome of one step; serialised straight into the JSON report."""

    index: int
    id: str
    action: str
    target: str | None = None
    status: str = "ok"
    attempts: int = 0
    elapsed_ms: float = 0.0
    engine: str | None = None
    strategy_index: int | None = None
    matched: int | None = None
    transport: str | None = None
    text: str | None = None
    error: str | None = None
    screenshot: str | None = None
    degraded: bool = False

    def as_dict(self) -> dict[str, Any]:
        """Serialise for JSON (``None`` fields dropped to keep reports readable)."""
        data: dict[str, Any] = {
            "index": self.index,
            "id": self.id,
            "action": self.action,
        }
        if self.target:
            data["target"] = self.target
        data["status"] = self.status
        data["attempts"] = self.attempts
        data["elapsed_ms"] = round(self.elapsed_ms, 1)
        for name in (
            "engine",
            "strategy_index",
            "matched",
            "transport",
            "text",
            "error",
            "screenshot",
        ):
            value = getattr(self, name)
            if value is not None:
                data[name] = value
        if self.degraded:
            data["degraded"] = True
        return data


@dataclass
class FlowResult:
    """Outcome of a whole flow run."""

    flow: str
    started_at: datetime
    elapsed_ms: float
    status: str
    steps: list[StepResult] = field(default_factory=list)
    error: str | None = None
    report_path: Path | None = None
    html_path: Path | None = None

    @property
    def ok(self) -> bool:
        """True when no step failed."""
        return self.status == "ok"

    def as_dict(self) -> dict[str, Any]:
        """Serialise for JSON reports."""
        data: dict[str, Any] = {
            "flow": self.flow,
            "started_at": self.started_at.isoformat(timespec="seconds"),
            "elapsed_ms": round(self.elapsed_ms, 1),
            "status": self.status,
            "steps": [step.as_dict() for step in self.steps],
        }
        if self.error:
            data["error"] = self.error
        return data


@dataclass
class RowResult:
    """One data row of a batch run (DESIGN.md §16.8)."""

    index: int
    variables: dict[str, Any]
    result: FlowResult

    def as_dict(self) -> dict[str, Any]:
        """Serialise one row (same step fields as a single run)."""
        data = self.result.as_dict()
        data.pop("flow", None)
        data.pop("started_at", None)
        return {
            "index": self.index,
            "vars": {key: str(value) for key, value in self.variables.items()},
            "status": data.pop("status"),
            "elapsed_ms": data.pop("elapsed_ms"),
            "steps": data.pop("steps"),
        }


@dataclass
class BatchResult:
    """A data-driven run: one :class:`FlowResult` per row."""

    flow: str
    started_at: datetime
    elapsed_ms: float
    status: str
    rows: list[RowResult] = field(default_factory=list)
    report_path: Path | None = None
    html_path: Path | None = None

    @property
    def ok(self) -> bool:
        """True when every row passed."""
        return self.status == "ok"

    def as_dict(self) -> dict[str, Any]:
        """Serialise for JSON / HTML reports (``rows`` shape)."""
        return {
            "flow": self.flow,
            "started_at": self.started_at.isoformat(timespec="seconds"),
            "elapsed_ms": round(self.elapsed_ms, 1),
            "status": self.status,
            "rows": [row.as_dict() for row in self.rows],
        }


class FlowRunner:
    """Execute a :class:`Flow` against an open :class:`RPA` session.

    Args:
        session: Facade used for every action (three libraries behind one API).
        report_dir: Where ``<run-id>.json`` and the screenshot folder go.
        capture_failures: Save a screenshot of the failing step.
        screenshot: Callable used on a failed step, injected for tests.
    """

    def __init__(
        self,
        session: RPA,
        *,
        report_dir: Path | str = DEFAULT_REPORT_DIR,
        capture_failures: bool = True,
        screenshot: Any | None = None,
        credentials: Any | None = None,
    ) -> None:
        self.session = session
        self.report_dir = Path(report_dir)
        self.capture_failures = capture_failures
        self._screenshot = screenshot
        if credentials is None:
            from elementrpa.core.credentials import CredentialStore

            credentials = CredentialStore()
        self.credentials = credentials

    # --------------------------------------------------------------- running

    def run(
        self,
        flow: Flow,
        *,
        variables: Mapping[str, Any] | None = None,
        run_id: str | None = None,
        shot_prefix: str = "",
        write_report: bool = True,
    ) -> FlowResult:
        """Run every step in order, stopping at the first exhausted failure.

        Args:
            flow: Validated flow (targets already resolvable).
            variables: Extra runtime values for ``{{vars.x}}``.
            run_id: Report / screenshot folder name; generated when omitted.
            shot_prefix: Prefix for screenshot files (batch runs pass ``row<n>_``).
            write_report: Skip writing when a batch will write one report.

        Returns:
            The run result; failed steps carry the error and a screenshot path.

        Raises:
            FlowInvalid: A placeholder cannot be resolved while rendering.
        """
        started = time.perf_counter()
        run_id = run_id or datetime.now().strftime("run-%Y%m%d-%H%M%S")
        context: dict[str, Any] = {
            "vars": {**flow.vars, **(variables or {})},
            "steps": {},
            "creds": self.credentials,
        }
        results: list[StepResult] = []
        failed = False

        for index, step in enumerate(flow.steps, start=1):
            if failed:
                results.append(self._skipped(index, step))
                continue
            result = self._run_step(index, step, flow, context, run_id, shot_prefix)
            results.append(result)
            if result.status != "ok":
                failed = True

        elapsed = (time.perf_counter() - started) * 1000
        outcome = FlowResult(
            flow=flow.name,
            started_at=datetime.now(),
            elapsed_ms=elapsed,
            status="failed" if failed else "ok",
            steps=results,
        )
        if write_report:
            outcome.report_path, outcome.html_path = write_reports(
                outcome.as_dict(), self.report_dir, run_id
            )
        return outcome

    def run_batch(
        self,
        flow: Flow,
        table: DataTable,
        *,
        variables: Mapping[str, Any] | None = None,
    ) -> BatchResult:
        """Run the flow once per data row, stopping at the first failed row.

        Args:
            flow: Validated flow.
            table: Parsed CSV / xlsx data (header names become variables).
            variables: Extra values merged into every row.

        Returns:
            The batch result with one row entry per executed row.

        Raises:
            FlowInvalid: A column the flow needs is missing (checked before the
                first row runs, DESIGN.md §16.8).
        """
        check_columns(table, flow_var_names(flow) - set(flow.vars))
        started = time.perf_counter()
        run_id = datetime.now().strftime("run-%Y%m%d-%H%M%S")
        rows: list[RowResult] = []
        failed = False

        for row in table.rows:
            if failed:
                break
            values = {**(variables or {}), **row.values}
            result = self.run(
                flow,
                variables=values,
                run_id=run_id,
                shot_prefix=f"row{row.index}_",
                write_report=False,
            )
            rows.append(RowResult(index=row.index, variables=row.values, result=result))
            failed = not result.ok

        outcome = BatchResult(
            flow=flow.name,
            started_at=datetime.now(),
            elapsed_ms=(time.perf_counter() - started) * 1000,
            status="failed" if failed else "ok",
            rows=rows,
        )
        outcome.report_path, outcome.html_path = write_reports(
            outcome.as_dict(), self.report_dir, run_id
        )
        return outcome

    # ---------------------------------------------------------------- singles

    def _run_step(
        self,
        index: int,
        step: FlowStep,
        flow: Flow,
        context: dict[str, Any],
        run_id: str,
        shot_prefix: str = "",
    ) -> StepResult:
        """Run one step with retries, filling the result record."""
        retry = step.retry or flow.defaults.retry
        timeout_ms = step.timeout_ms or flow.defaults.timeout_ms
        attempts = 0
        started = time.perf_counter()
        result = StepResult(
            index=index,
            id=step.key,
            action=step.action.value,
            target=step.target,
        )

        # Rendering happens before the retry loop: a missing variable is a flow
        # bug (FlowInvalid), not something a retry could fix.
        rendered = self._render_step(step, context)
        secret_name = next(
            (
                name.split(".", 1)[1]
                for name in sorted(step_placeholders(step))
                if name.startswith("creds.")
            ),
            None,
        )

        while True:
            attempts += 1
            result.attempts = attempts
            try:
                produced = self._execute(step, rendered, timeout_ms)
            except ElementRPAError as exc:
                if attempts <= retry.times:
                    time.sleep(retry.delay_ms(attempts) / 1000)
                    continue
                result.status = "failed"
                result.error = f"{type(exc).__name__}: {exc}"
                result.elapsed_ms = (time.perf_counter() - started) * 1000
                result.screenshot = self._failure_shot(
                    step, run_id, index, shot_prefix
                )
                return result

            result.elapsed_ms = (time.perf_counter() - started) * 1000
            self._absorb(result, produced)
            self._tag_transport(result, step)
            if secret_name:
                result.text = f"<cred:{secret_name}>"
            context["steps"][step.key] = self._context_entry(result, produced)
            return result

    def _tag_transport(self, result: StepResult, step: FlowStep) -> None:
        """Record which browser channel served a browser step (DESIGN §19.10).

        Only ``ActionResult``-producing steps carry ``transport`` by themselves;
        ``goto`` / ``wait`` / ``assert_that`` return nothing, yet they are exactly
        the steps whose failure message starts with "which channel was this?".
        Desktop / image steps keep ``None`` so the report does not lie.
        """
        if result.transport is not None:
            return
        transport = getattr(self.session, "transport", "unknown")
        if transport not in ("cdp", "native", "extension"):
            return
        if step.action is StepAction.GOTO:
            result.transport = transport
            return
        if not step.target:
            return
        try:
            target = self.session.lib.get(step.target)
        except ElementRPAError:
            return
        if target.kind.value == "browser":
            result.transport = transport

    def _render_step(self, step: FlowStep, context: dict[str, Any]) -> dict[str, Any]:
        """Render every field a step will use (raises on a dangling reference)."""
        return {
            "text": render_flow_value(step.text, context),
            "url": render_flow_value(step.url, context),
            "value": render_flow_value(step.value, context),
            "params": render_flow_value(step.params, context) or None,
        }

    def _execute(
        self, step: FlowStep, rendered: dict[str, Any], timeout_ms: int
    ) -> Any:
        """Perform the step's action and return its raw result."""
        session = self.session
        target = step.target
        params = rendered["params"]

        if step.action is StepAction.GOTO:
            session.goto(str(rendered["url"]))
            return None
        if step.action is StepAction.SLEEP:
            time.sleep((step.ms or 0) / 1000)
            return None

        assert target is not None  # guarded by FlowStep validation
        if step.action is StepAction.CLICK:
            return session.click(target, timeout_ms=timeout_ms, params=params)
        if step.action is StepAction.INPUT:
            return session.input(
                target,
                "" if rendered["text"] is None else str(rendered["text"]),
                timeout_ms=timeout_ms,
                params=params,
            )
        if step.action is StepAction.READ:
            return session.read(target, timeout_ms=timeout_ms, params=params)
        if step.action is StepAction.COUNT:
            return session.count(target, timeout_ms=timeout_ms, params=params)
        if step.action is StepAction.WAIT:
            session.wait(
                target,
                state=step.state or "appear",
                timeout_ms=timeout_ms,
                params=params,
            )
            return None
        if step.action is StepAction.ASSERT_THAT:
            session.assert_that(
                target,
                step.condition or "exists",
                value=rendered["value"],
                timeout_ms=timeout_ms,
                params=params,
            )
            return None
        if step.action is StepAction.SCREENSHOT:
            return session.screenshot(target, timeout_ms=timeout_ms, params=params)
        if step.action is StepAction.SCROLL:
            session.scroll(target, step.amount or 500)
            return None
        raise AssertionError(f"unhandled action {step.action!r}")

    # ----------------------------------------------------------------- records

    def _absorb(self, result: StepResult, produced: Any) -> None:
        """Copy engine / matched / text facts from an action result or value."""
        if produced is None:
            return
        if isinstance(produced, str):
            result.text = produced[:TEXT_PREVIEW]
            return
        if isinstance(produced, int):
            result.matched = produced
            return
        if isinstance(produced, bytes):
            result.text = f"<png {len(produced)} bytes>"
            return
        for name in ("engine", "strategy_index", "matched", "transport"):
            value = getattr(produced, name, None)
            if value is not None:
                setattr(result, name, value)
        if getattr(produced, "degraded", False):
            result.degraded = True

    def _context_entry(self, result: StepResult, produced: Any) -> dict[str, Any]:
        """What later steps may reference as ``{{steps.<key>.<field>}}``."""
        entry: dict[str, Any] = {
            "status": result.status,
            "action": result.action,
        }
        for name in ("text", "matched", "engine", "strategy_index"):
            value = getattr(result, name)
            if value is not None:
                entry[name] = value
        entry["count"] = result.matched if isinstance(produced, int) else None
        return {key: value for key, value in entry.items() if value is not None}

    def _failure_shot(
        self, step: FlowStep, run_id: str, index: int, prefix: str = ""
    ) -> str | None:
        """Save a screenshot of the failed step (target first, then full screen)."""
        if not self.capture_failures:
            return None
        shot = self._screenshot or self._default_screenshot
        try:
            png = shot(step.target)
        except Exception:  # noqa: BLE001 - evidence must never mask the failure
            return None
        folder = self.report_dir / run_id
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{prefix}step-{index}_{step.key}.png"
        try:
            path.write_bytes(png)
        except OSError:
            return None
        return str(path)

    def _default_screenshot(self, target: str | None) -> bytes:
        """Capture the target when known, otherwise the whole screen."""
        if target:
            return self.session.screenshot(target)
        from elementrpa.drivers.image import ImageDriver

        with ImageDriver(".") as shotter:
            return shotter.png_bytes(None)

    def _skipped(self, index: int, step: FlowStep) -> StepResult:
        """Record a step that never ran because an earlier one failed."""
        return StepResult(
            index=index,
            id=step.key,
            action=step.action.value,
            target=step.target,
            status="skipped",
        )

