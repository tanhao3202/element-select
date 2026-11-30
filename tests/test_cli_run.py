"""`elementrpa run` wiring (DESIGN §16.4, exit codes 0/1/2).

The facade is replaced with a recorder: what matters here is the CLI contract —
report path, exit code, variable parsing — not the drivers.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, ClassVar, Self

import pytest
from typer.testing import CliRunner

import elementrpa
from elementrpa.cli import app
from elementrpa.core.errors import LocateTimeout

BUTTON = "browser/poc/login/登录按钮"


class FakeRPA:
    """Minimal facade stand-in (context manager + the methods flows call)."""

    calls: ClassVar[list[tuple[str, Any]]] = []
    fail_on: ClassVar[str | None] = None

    def __init__(self, project_root: Any = None) -> None:
        self.project_root = project_root
        FakeRPA.calls = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def _maybe_fail(self, name: str) -> None:
        if FakeRPA.fail_on == name:
            raise LocateTimeout(name, ["0 命中"], 0.01)

    def goto(self, url: str) -> None:
        FakeRPA.calls.append(("goto", url))

    def click(self, target: str, **kwargs: Any) -> None:
        FakeRPA.calls.append(("click", target))
        self._maybe_fail("click")

    def input(self, target: str, text: str, **kwargs: Any) -> None:
        FakeRPA.calls.append(("input", (target, text)))

    def read(self, target: str, **kwargs: Any) -> str:
        FakeRPA.calls.append(("read", target))
        return "SO-1"

    def count(self, target: str, **kwargs: Any) -> int:
        FakeRPA.calls.append(("count", target))
        return 1

    def wait(self, target: str, **kwargs: Any) -> None:
        FakeRPA.calls.append(("wait", target))

    def assert_that(self, target: str, condition: str, **kwargs: Any) -> None:
        FakeRPA.calls.append(("assert_that", (target, condition)))

    def screenshot(self, target: str, **kwargs: Any) -> bytes:
        return b"PNG"

    def scroll(self, target: str, amount: int = 500) -> None:
        FakeRPA.calls.append(("scroll", (target, amount)))

    def close(self) -> None:
        return None


@pytest.fixture()
def project(tmp_path: Path, project_root: Path) -> Path:
    """Throw-away project with a writable flow directory."""
    dest = tmp_path / "proj"
    shutil.copytree(project_root / "library", dest / "library")
    (dest / "library" / "flows").mkdir(exist_ok=True)
    return dest


@pytest.fixture()
def fake(monkeypatch: pytest.MonkeyPatch) -> type[FakeRPA]:
    monkeypatch.setattr(elementrpa, "RPA", FakeRPA)
    FakeRPA.fail_on = None
    return FakeRPA


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


def _write_flow(project: Path, body: str, name: str = "演示") -> None:
    (project / "library" / "flows" / f"{name}.yaml").write_text(body, encoding="utf-8")


def _invoke(runner: CliRunner, project: Path, *args: str):
    return runner.invoke(app, ["--project", str(project), *args])


FLOW = f"""name: 演示
steps:
  - action: goto
    url: https://example.com
  - action: click
    target: {BUTTON}
"""


def test_run_executes_a_flow_and_reports_the_path(
    runner: CliRunner, project: Path, fake: type[FakeRPA], tmp_path: Path
) -> None:
    _write_flow(project, FLOW)
    result = _invoke(
        runner, project, "run", "演示", "--report-dir", str(tmp_path / "rep")
    )

    assert result.exit_code == 0, result.output
    assert "流程 演示：2 步 · ok" in result.output
    assert "报告：" in result.output
    assert [name for name, _ in fake.calls] == ["goto", "click"]


def test_run_exits_1_when_a_step_fails(
    runner: CliRunner, project: Path, fake: type[FakeRPA]
) -> None:
    _write_flow(project, FLOW)
    fake.fail_on = "click"

    result = _invoke(runner, project, "run", "演示", "--no-shot")

    assert result.exit_code == 1
    assert "[FAIL]" in result.output
    assert "LocateTimeout" in result.output


def test_run_exits_2_for_an_unknown_flow(
    runner: CliRunner, project: Path, fake: type[FakeRPA]
) -> None:
    result = _invoke(runner, project, "run", "不存在")

    assert result.exit_code == 2
    assert "流程不存在" in result.stdout + result.output


def test_run_exits_2_for_a_dangling_target(
    runner: CliRunner, project: Path, fake: type[FakeRPA]
) -> None:
    _write_flow(project, FLOW.replace(BUTTON, "browser/poc/login/没这个"))
    result = _invoke(runner, project, "run", "演示")

    assert result.exit_code == 2
    assert "不存在的元素" in result.stdout + result.output


def test_run_passes_variables_to_the_steps(
    runner: CliRunner, project: Path, fake: type[FakeRPA]
) -> None:
    _write_flow(
        project,
        f"""name: 演示
vars:
  user: default
steps:
  - action: input
    target: {BUTTON}
    text: "{{{{vars.user}}}}"
""",
    )
    result = _invoke(runner, project, "run", "演示", "-v", "user=override", "--no-shot")

    assert result.exit_code == 0, result.output
    assert fake.calls[0] == ("input", (BUTTON, "override"))


def test_run_rejects_a_malformed_variable(
    runner: CliRunner, project: Path, fake: type[FakeRPA]
) -> None:
    _write_flow(project, FLOW)
    result = _invoke(runner, project, "run", "演示", "-v", "oops")

    assert result.exit_code != 0
    assert "k=v" in result.output


def test_run_json_output_is_machine_readable(
    runner: CliRunner, project: Path, fake: type[FakeRPA], tmp_path: Path
) -> None:
    _write_flow(project, FLOW)
    result = _invoke(
        runner,
        project,
        "run",
        "演示",
        "--json",
        "--report-dir",
        str(tmp_path / "rep"),
    )

    payload = json.loads(result.output)
    assert payload["ok"] is True
    assert payload["flow"] == "演示"
    assert [step["status"] for step in payload["steps"]] == ["ok", "ok"]
    assert Path(payload["report"]).is_file()


def test_run_reads_the_flow_from_the_library(
    runner: CliRunner, project: Path, fake: type[FakeRPA]
) -> None:
    """Flows live under library/flows and must not appear as elements."""
    _write_flow(project, FLOW)
    listed = _invoke(runner, project, "lib", "list")

    assert listed.exit_code == 0
    assert "演示" not in listed.output


def test_audit_covers_broken_flows(
    runner: CliRunner, project: Path, fake: type[FakeRPA]
) -> None:
    _write_flow(project, "name: 坏流程\nsteps: []\n", name="坏流程")
    result = _invoke(runner, project, "lib", "audit")

    assert result.exit_code == 1
    assert "流程 坏流程:" in result.output


# ------------------------------------------------------------------ 数据驱动

INPUT_FLOW = f"""name: 演示
steps:
  - action: input
    target: {BUTTON}
    text: "{{{{vars.order}}}}"
"""


def _csv(path: Path, rows: list[str], header: str = "order") -> Path:
    path.write_text(header + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return path


def test_run_with_data_executes_one_row_per_record(
    runner: CliRunner, project: Path, fake: type[FakeRPA], tmp_path: Path
) -> None:
    _write_flow(project, INPUT_FLOW)
    data = _csv(tmp_path / "rows.csv", ["A", "B"])

    result = _invoke(
        runner,
        project,
        "run",
        "演示",
        "--data",
        str(data),
        "--report-dir",
        str(tmp_path / "rep"),
    )

    assert result.exit_code == 0, result.output
    assert "2/2 行" in result.output
    assert fake.calls == [
        ("input", (BUTTON, "A")),
        ("input", (BUTTON, "B")),
    ]


def test_run_with_data_reports_a_missing_column_before_running(
    runner: CliRunner, project: Path, fake: type[FakeRPA], tmp_path: Path
) -> None:
    _write_flow(project, INPUT_FLOW)
    data = _csv(tmp_path / "rows.csv", ["A"], header="other")

    result = _invoke(runner, project, "run", "演示", "--data", str(data))

    assert result.exit_code == 2
    assert "缺少列" in result.stdout + result.output
    assert fake.calls == []


def test_run_with_data_limit_only_runs_the_first_rows(
    runner: CliRunner, project: Path, fake: type[FakeRPA], tmp_path: Path
) -> None:
    _write_flow(project, INPUT_FLOW)
    data = _csv(tmp_path / "rows.csv", ["A", "B", "C"])

    result = _invoke(
        runner, project, "run", "演示", "--data", str(data), "--limit", "1"
    )

    assert result.exit_code == 0, result.output
    assert len(fake.calls) == 1


def test_run_with_data_json_uses_the_rows_shape(
    runner: CliRunner, project: Path, fake: type[FakeRPA], tmp_path: Path
) -> None:
    _write_flow(project, INPUT_FLOW)
    data = _csv(tmp_path / "rows.csv", ["A"])

    result = _invoke(
        runner,
        project,
        "run",
        "演示",
        "--data",
        str(data),
        "--json",
        "--report-dir",
        str(tmp_path / "rep"),
    )

    payload = json.loads(result.output)
    assert payload["rows"][0]["vars"] == {"order": "A"}
    assert payload["html"].endswith(".html")


def test_run_with_a_missing_data_file_exits_2(
    runner: CliRunner, project: Path, fake: type[FakeRPA], tmp_path: Path
) -> None:
    _write_flow(project, INPUT_FLOW)
    result = _invoke(runner, project, "run", "演示", "--data", str(tmp_path / "no.csv"))

    assert result.exit_code == 2
    assert "数据文件不存在" in result.stdout + result.output
