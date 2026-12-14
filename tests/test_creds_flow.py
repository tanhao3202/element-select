"""`{{creds.x}}` in flows, report redaction, and the cred CLI (DESIGN §17).

A password must never reach a YAML file, a report or a log line: these tests pin
all three paths.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

import elementrpa
from elementrpa.cli import app
from elementrpa.core.credentials import PATH_ENV, CredentialStore
from elementrpa.core.errors import CredentialMissing
from elementrpa.core.flows import Flow, render_flow_value
from elementrpa.core.runner import FlowRunner

# DPAPI 只在 Windows 上存在（Linux CI 跳过；Windows 矩阵继续覆盖）：
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI 仅在 Windows 可用")

BUTTON = "browser/poc/login/登录按钮"


@pytest.fixture()
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CredentialStore:
    monkeypatch.setenv(PATH_ENV, str(tmp_path / "credentials.dat"))
    return CredentialStore()


# ------------------------------------------------------------------ rendering


def test_creds_namespace_resolves_through_the_store(store: CredentialStore) -> None:
    store.set("erp_pwd", "s3cret")
    context: dict[str, Any] = {"vars": {}, "steps": {}, "creds": store}

    assert render_flow_value("{{creds.erp_pwd}}", context) == "s3cret"


def test_creds_inside_a_larger_string(store: CredentialStore) -> None:
    store.set("user", "admin")
    context: dict[str, Any] = {"vars": {}, "steps": {}, "creds": store}
    assert render_flow_value("u={{creds.user}}", context) == "u=admin"


def test_unknown_credential_propagates_with_the_known_list(
    store: CredentialStore,
) -> None:
    store.set("user", "admin")
    context: dict[str, Any] = {"vars": {}, "steps": {}, "creds": store}

    with pytest.raises(CredentialMissing, match="user"):
        render_flow_value("{{creds.erp_pwd}}", context)


def test_missing_store_is_a_flow_error() -> None:
    from elementrpa.core.errors import FlowInvalid

    with pytest.raises(FlowInvalid, match="没有配置凭据库"):
        render_flow_value("{{creds.x}}", {"vars": {}, "steps": {}})


# --------------------------------------------------------------------- runner


class RecordingSession:
    """Session that records what it was asked to type."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    def input(self, target: str, text: str, **kwargs: Any) -> None:
        self.calls.append(("input", text))

    def click(self, target: str, **kwargs: Any) -> None:
        self.calls.append(("click", target))

    def close(self) -> None:
        return None


def _flow(text: str) -> Flow:
    return Flow.model_validate(
        {
            "name": "登录",
            "steps": [{"action": "input", "target": BUTTON, "text": text, "id": "pwd"}],
        }
    )


def test_runner_types_the_secret(tmp_path: Path, store: CredentialStore) -> None:
    store.set("erp_pwd", "s3cret")
    session = RecordingSession()
    runner = FlowRunner(
        session, report_dir=tmp_path / "rep", credentials=store, capture_failures=False
    )

    result = runner.run(_flow("{{creds.erp_pwd}}"))

    assert result.ok is True
    assert session.calls == [("input", "s3cret")]


def test_report_redacts_credential_steps(
    tmp_path: Path, store: CredentialStore
) -> None:
    store.set("erp_pwd", "s3cret")
    runner = FlowRunner(
        RecordingSession(),
        report_dir=tmp_path / "rep",
        credentials=store,
        capture_failures=False,
    )

    result = runner.run(_flow("{{creds.erp_pwd}}"))

    assert result.steps[0].text == "<cred:erp_pwd>"
    payload = json.loads(Path(result.report_path).read_text(encoding="utf-8"))
    assert "s3cret" not in json.dumps(payload, ensure_ascii=False)
    assert payload["steps"][0]["text"] == "<cred:erp_pwd>"


# ------------------------------------------------------------------------ cli


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture()
def project(tmp_path: Path, project_root: Path) -> Path:
    dest = tmp_path / "proj"
    shutil.copytree(project_root / "library", dest / "library")
    return dest


def test_cred_set_stores_without_echoing(
    runner: CliRunner, store: CredentialStore, project: Path
) -> None:
    result = runner.invoke(
        app,
        ["--project", str(project), "cred", "set", "erp_pwd"],
        input="s3cret\ns3cret\n",
    )

    assert result.exit_code == 0, result.output
    assert "s3cret" not in result.output
    assert store.require("erp_pwd") == "s3cret"


def test_cred_set_rejects_a_mismatch(
    runner: CliRunner, store: CredentialStore, project: Path
) -> None:
    result = runner.invoke(
        app,
        ["--project", str(project), "cred", "set", "erp_pwd"],
        input="one\ntwo\n",
    )

    assert result.exit_code == 1
    assert "不一致" in result.output
    assert store.names() == []


def test_cred_list_shows_names_only(
    runner: CliRunner, store: CredentialStore, project: Path
) -> None:
    store.set("erp_pwd", "s3cret")
    result = runner.invoke(app, ["--project", str(project), "cred", "list"])

    assert result.exit_code == 0
    assert "erp_pwd" in result.output
    assert "s3cret" not in result.output


def test_cred_rm_reports_a_missing_name(
    runner: CliRunner, store: CredentialStore, project: Path
) -> None:
    result = runner.invoke(app, ["--project", str(project), "cred", "rm", "nope"])

    assert result.exit_code == 1
    assert "没有这条凭据" in result.output


def test_cred_rm_deletes(runner: CliRunner, store: CredentialStore, project: Path) -> None:
    store.set("erp_pwd", "s3cret")
    result = runner.invoke(app, ["--project", str(project), "cred", "rm", "erp_pwd"])

    assert result.exit_code == 0
    assert store.names() == []


def test_facade_cred_reads_the_store(store: CredentialStore, project: Path) -> None:
    store.set("erp_pwd", "s3cret")
    session = elementrpa.RPA(project)
    try:
        assert session.cred("erp_pwd") == "s3cret"
    finally:
        session.close()
