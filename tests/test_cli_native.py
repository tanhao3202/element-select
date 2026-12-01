"""`elementrpa native` 子命令（不连 Chrome）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Self

import pytest
from typer.testing import CliRunner

from elementrpa.cli import app
from elementrpa.native import install as installer


class _FakeKey:
    def __init__(self, path: str) -> None:
        self.path = path

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False


class _FakeRegistry:
    HKEY_CURRENT_USER = "HKCU"
    REG_SZ = 1

    def __init__(self) -> None:
        self.entries: dict[str, str] = {}

    def CreateKey(self, root: Any, path: str) -> _FakeKey:
        return _FakeKey(path)

    def SetValueEx(
        self, key: _FakeKey, name: str, reserved: int, kind: int, value: str
    ) -> None:
        self.entries[key.path] = value

    def OpenKey(self, root: Any, path: str) -> _FakeKey:
        raise FileNotFoundError(path)


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


def test_native_info_without_install_exits_1(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(installer, "manifest_path", lambda: tmp_path / "absent.json")
    monkeypatch.setattr(installer, "winreg", _FakeRegistry())

    result = runner.invoke(app, ["native", "info", "--timeout", "0.2"])

    assert result.exit_code == 1
    combined = result.stdout + str(result.exception or "")
    assert "缺失" in combined or "未注册" in combined


def test_native_install_writes_manifest_and_reports_registry(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = _FakeRegistry()
    host = tmp_path / "elementrpa-native-host.exe"
    host.write_bytes(b"stub")
    target = tmp_path / "com.elementrpa.bridge.json"
    monkeypatch.setattr(installer, "winreg", registry)
    monkeypatch.setattr(installer, "host_executable", lambda: host)
    monkeypatch.setattr(installer, "manifest_path", lambda: target)

    result = runner.invoke(app, ["native", "install"])

    assert result.exit_code == 0, result.output
    manifest = json.loads(target.read_text(encoding="utf-8"))
    assert manifest["path"] == str(host)
    assert any("Chrome" in key for key in registry.entries)
    assert "native info" in result.output
