"""`elementrpa native` 子命令（不连 Chrome）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Self

import pytest
from typer.testing import CliRunner

from elementrpa.cli import app
from elementrpa.native import install as installer

EXT = Path(__file__).resolve().parents[1] / "extension"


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


class _NoClientServer:
    """桩掉管道：本机 Chrome 真开着时，真实 host 会抢先连上来，把退出码变成 0。"""

    def start(self) -> Self:
        return self

    def wait_for_client(self, timeout: float = 3.0) -> bool:
        return False

    def stop(self) -> None:
        return None


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


def test_native_info_without_install_exits_1(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(installer, "manifest_path", lambda: tmp_path / "absent.json")
    monkeypatch.setattr(installer, "winreg", _FakeRegistry())
    monkeypatch.setattr(installer, "extension_install_dir", lambda: tmp_path / "ext")
    monkeypatch.setattr("elementrpa.native.pipe.PipeServer", _NoClientServer)

    result = runner.invoke(app, ["native", "info", "--timeout", "0.2"])

    assert result.exit_code == 1
    combined = result.stdout + str(result.exception or "")
    assert "缺失" in combined or "未注册" in combined
    assert "未部署" in combined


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
    monkeypatch.setattr(installer, "extension_install_dir", lambda: tmp_path / "ext")
    monkeypatch.setattr(installer, "extension_source_dir", lambda: EXT)

    result = runner.invoke(app, ["native", "install"])

    assert result.exit_code == 0, result.output
    manifest = json.loads(target.read_text(encoding="utf-8"))
    assert manifest["path"] == str(host)
    assert any("Chrome" in key for key in registry.entries)
    assert "native info" in result.output
    # 扩展必须被部署到安装目录，且提示指向它而不是仓库里的 extension/
    assert (tmp_path / "ext" / "manifest.json").is_file()
    assert str(tmp_path / "ext") in result.output
    assert "不要选仓库里的 extension/" in result.output


def _stub_install(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep ``setup`` off the real registry and off the real extension dir."""
    monkeypatch.setattr(
        installer,
        "deploy_extension",
        lambda: {"dir": tmp_path / "ext", "version": "0.4.0", "files": ["a", "b"]},
    )
    monkeypatch.setattr(
        installer,
        "install",
        lambda **kwargs: {
            "manifest": tmp_path / "manifest.json",
            "browsers": {"chrome": "Software\\Google\\Chrome\\NativeMessagingHosts\\x"},
        },
    )


def test_setup_creates_library_skeleton_and_points_at_the_manual_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ELEMENTRPA_HOME", str(tmp_path))
    _stub_install(monkeypatch, tmp_path)

    result = CliRunner().invoke(app, ["setup"])

    assert result.exit_code == 0, result.output
    for name in ("browser", "desktop", "image", "flows"):
        assert (tmp_path / "library" / name).is_dir()
    assert "新建" in result.output
    # 最后一步必须明说是人做的，否则用户会以为程序装完了
    assert "chrome://extensions" in result.output


def test_setup_second_run_reuses_the_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ELEMENTRPA_HOME", str(tmp_path))
    _stub_install(monkeypatch, tmp_path)
    runner = CliRunner()

    runner.invoke(app, ["setup"])
    second = runner.invoke(app, ["setup"])

    assert second.exit_code == 0, second.output
    assert "已存在" in second.output
