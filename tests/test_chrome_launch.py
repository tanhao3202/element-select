"""``elementrpa chrome`` — launching a debuggable Chrome (DESIGN.md §18.5, §21).

The flags are the contract: Chrome 136+ silently ignores the debugging port on a
default profile, so "the user-data-dir flag is present" is not cosmetic, it is
the difference between a working channel and a port that never opens.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest
from typer.testing import CliRunner

from elementrpa import chrome
from elementrpa.cli import app
from elementrpa.paths import HOME_ENV

runner = CliRunner()


def test_build_args_always_pins_a_non_default_profile(tmp_path: Path) -> None:
    args = chrome.build_args(Path("C:/chrome.exe"), port=9333, profile=tmp_path / "p")

    assert args[0] == str(Path("C:/chrome.exe"))
    assert "--remote-debugging-port=9333" in args
    # Chrome 136+ 忽略默认 profile 上的调试端口，这一条不能省
    assert f"--user-data-dir={tmp_path / 'p'}" in args
    assert "--no-first-run" in args


def test_find_chrome_prefers_the_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = tmp_path / "chrome.exe"
    fake.write_bytes(b"")
    monkeypatch.setenv("ELEMENTRPA_CHROME", str(fake))

    assert chrome.find_chrome() == fake


def test_find_chrome_error_names_the_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ELEMENTRPA_CHROME", raising=False)
    monkeypatch.setattr(chrome, "_CANDIDATE_PATHS", ())

    with pytest.raises(FileNotFoundError) as excinfo:
        chrome.find_chrome()

    assert "ELEMENTRPA_CHROME" in str(excinfo.value)


def test_debug_profile_lives_under_the_data_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(HOME_ENV, str(tmp_path))

    assert chrome.debug_profile_dir() == tmp_path / chrome.PROFILE_DIRNAME


def test_port_is_open_reports_false_for_a_closed_port() -> None:
    # Port 1 上不会有 CDP 端点；这里只要求"不抛异常、返回 False"
    assert chrome.port_is_open(1, timeout_s=0.2) is False


def test_cli_registers_the_chrome_command() -> None:
    result = runner.invoke(app, ["chrome", "--help"])

    assert result.exit_code == 0, result.output
    # 帮助面板的排版随终端宽度变化（CI 窄宽度下选项名会被折行/截断），
    # 直接检查命令注册与参数签名，不依赖渲染结果
    commands = {command.name: command.callback for command in app.registered_commands}
    assert "chrome" in commands
    assert "port" in inspect.signature(commands["chrome"]).parameters
