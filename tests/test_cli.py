"""CLI wiring tests (no browser needed)."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from elementrpa.cli import app
from elementrpa.library.library import ElementLibrary

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def project(tmp_path: Path, project_root: Path) -> Path:
    """A throw-away copy of the project library."""
    dest = tmp_path / "proj"
    shutil.copytree(project_root / "library", dest / "library")
    return dest


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


def _invoke(runner: CliRunner, project: Path, *args: str):
    return runner.invoke(app, ["--project", str(project), *args])


def test_list_and_tree(runner: CliRunner, project: Path) -> None:
    listed = _invoke(runner, project, "lib", "list")
    assert listed.exit_code == 0
    assert "tgt_000001" in listed.output
    assert "browser/poc/login/登录按钮" in listed.output
    assert "desktop/shadowbot/指令搜索框" in listed.output, "桌面元素也要列出"
    # Count follows the library instead of a hard-coded number that breaks
    # every time an element is added.
    total = len(ElementLibrary(project / "library").all_targets())
    assert f"共 {total} 个元素" in listed.output

    tree = _invoke(runner, project, "lib", "tree")
    assert tree.exit_code == 0
    assert "PoC 验证 (poc)" in tree.output
    assert "登录表单 (login)" in tree.output
    assert "登录按钮  [tgt_000001]" in tree.output
    assert "影刀设计器 (shadowbot)" in tree.output


def test_list_json(runner: CliRunner, project: Path) -> None:
    result = _invoke(runner, project, "lib", "list", "browser/poc/login", "--json")
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert len(data) >= 3
    assert {item["name"] for item in data} >= {"登录按钮", "用户名输入框"}


def test_audit_clean(runner: CliRunner, project: Path) -> None:
    result = _invoke(runner, project, "lib", "audit")
    assert result.exit_code == 0
    assert "体检通过" in result.output


def test_audit_fails_on_broken_target(runner: CliRunner, project: Path) -> None:
    broken = project / "library/browser/poc/login/tgt_000099.yaml"
    broken.write_text(
        "id: tgt_000099\nname: 坏元素\nkind: browser\nstrategies: []\n",
        encoding="utf-8",
    )
    result = _invoke(runner, project, "lib", "audit")
    assert result.exit_code == 1
    assert "empty strategy chain" in result.output


def test_export_import_roundtrip(runner: CliRunner, project: Path, tmp_path: Path) -> None:
    archive = tmp_path / "orders.zip"
    exported = _invoke(
        runner, project, "lib", "export", "browser/poc/orders", "-o", str(archive)
    )
    assert exported.exit_code == 0, exported.output
    assert archive.is_file()
    with zipfile.ZipFile(archive) as zf:
        assert "manifest.yaml" in zf.namelist()

    imported = _invoke(
        runner, project, "lib", "import", str(archive), "--group", "browser/shared/orders"
    )
    assert imported.exit_code == 0, imported.output
    assert "id 重映射 5 个" in imported.output

    listed = _invoke(runner, project, "lib", "list", "browser/shared/orders", "--json")
    assert listed.exit_code == 0
    assert len(json.loads(listed.output)) == 5

    audit = _invoke(runner, project, "lib", "audit")
    assert audit.exit_code == 0, audit.output


def test_import_skip(runner: CliRunner, project: Path, tmp_path: Path) -> None:
    archive = tmp_path / "orders.zip"
    _invoke(runner, project, "lib", "export", "browser/poc/orders", "-o", str(archive))
    first = _invoke(
        runner, project, "lib", "import", str(archive), "--group", "browser/shared/orders"
    )
    assert first.exit_code == 0

    second = _invoke(
        runner,
        project,
        "lib",
        "import",
        str(archive),
        "--group",
        "browser/shared/orders",
        "--conflict",
        "skip",
    )
    assert second.exit_code == 0, second.output
    assert "跳过 5 个" in second.output


def test_import_rejects_tampered_package(
    runner: CliRunner, project: Path, tmp_path: Path
) -> None:
    archive = tmp_path / "orders.zip"
    _invoke(runner, project, "lib", "export", "browser/poc/orders", "-o", str(archive))

    tampered = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(tampered, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.endswith("tgt_000007.yaml"):
                data = data.replace(b"tgt_000007", b"tgt_000099")
            dst.writestr(item, data)

    result = _invoke(runner, project, "lib", "import", str(tampered))
    assert result.exit_code == 1
    assert "checksum mismatch" in result.output


def test_rename_group(runner: CliRunner, project: Path) -> None:
    result = _invoke(
        runner, project, "lib", "rename-group", "browser/poc/login", "browser/poc/signin"
    )
    assert result.exit_code == 0, result.output

    listed = _invoke(runner, project, "lib", "list")
    assert "browser/poc/signin/登录按钮" in listed.output
    assert "browser/poc/login/登录按钮" not in listed.output


def test_missing_library_exits_with_hint(runner: CliRunner, tmp_path: Path) -> None:
    result = _invoke(runner, tmp_path, "lib", "list")
    assert result.exit_code == 2
    assert "library" in result.output.lower()
