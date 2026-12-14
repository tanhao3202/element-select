"""native host 注册（manifest + 当前用户注册表），不写真实注册表。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Self

import pytest

from elementrpa.native import install as installer

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "extension"


class _FakeKey:
    def __init__(self, path: str) -> None:
        self.path = path

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False


class _FakeRegistry:
    """够用的 winreg 替身：只记 CreateKey/SetValueEx，DeleteKey 报"不存在"。"""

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

    def DeleteKey(self, root: Any, path: str) -> None:
        if path in self.entries:
            del self.entries[path]
            return
        raise FileNotFoundError(path)

    def OpenKey(self, root: Any, path: str) -> _FakeKey:
        if path not in self.entries:
            raise FileNotFoundError(path)
        return _FakeKey(path)

    def QueryValueEx(self, key: _FakeKey, name: str) -> tuple[str, int]:
        return self.entries[key.path], 1


def test_extension_id_matches_the_shipped_key() -> None:
    """扩展装了固定 `key`，ID 就必须等于 host manifest 里允许的那个。"""
    manifest = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["key"], "扩展 manifest 缺 key：解压加载的 ID 会随目录变化"
    assert installer.extension_id_from_key(manifest["key"]) == installer.EXTENSION_ID


def test_manifest_shape_is_what_chrome_expects(tmp_path: Path) -> None:
    manifest = installer.build_manifest(tmp_path / "host.exe")

    assert manifest["name"] == installer.HOST_NAME
    assert manifest["type"] == "stdio"
    assert manifest["path"].endswith("host.exe")
    assert manifest["allowed_origins"] == [f"chrome-extension://{installer.EXTENSION_ID}/"]


def test_install_writes_manifest_and_points_the_registry_at_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = _FakeRegistry()
    monkeypatch.setattr(installer, "winreg", registry)
    target = tmp_path / "com.elementrpa.bridge.json"
    host = tmp_path / "elementrpa-native-host.exe"
    host.write_bytes(b"stub")

    result = installer.install(
        browsers=("chrome", "edge"),
        host_path=host,
        manifest=target,
    )

    written = json.loads(target.read_text(encoding="utf-8"))
    assert written["path"] == str(host)
    assert result["browsers"] == {
        "chrome": rf"Software\Google\Chrome\NativeMessagingHosts\{installer.HOST_NAME}",
        "edge": rf"Software\Microsoft\Edge\NativeMessagingHosts\{installer.HOST_NAME}",
    }
    assert registry.entries[result["browsers"]["chrome"]] == str(target)


def test_install_refuses_unknown_browser(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="不认识的浏览器"):
        installer.install(browsers=("firefox",), manifest=tmp_path / "x.json")


def test_uninstall_removes_manifest_and_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = _FakeRegistry()
    monkeypatch.setattr(installer, "winreg", registry)
    monkeypatch.setattr(installer, "manifest_path", lambda: tmp_path / "m.json")
    target = tmp_path / "m.json"
    target.write_text("{}", encoding="utf-8")
    registry.entries[
        rf"Software\Google\Chrome\NativeMessagingHosts\{installer.HOST_NAME}"
    ] = str(target)

    removed = installer.uninstall()

    assert not target.exists()
    assert any("HKCU" in item or "Google" in item for item in removed)


def test_status_reports_missing_install_without_raising(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = _FakeRegistry()
    monkeypatch.setattr(installer, "winreg", registry)
    monkeypatch.setattr(installer, "manifest_path", lambda: tmp_path / "absent.json")

    state = installer.status()

    assert state["manifest_exists"] is False
    assert state["registered"] == {}
    assert state["extension_id"] == installer.EXTENSION_ID


# ------------------------------------------------------- 扩展部署（离开 git 工作区）


@pytest.fixture()
def fake_source(tmp_path: Path) -> Path:
    """源目录：只有扩展本体该被复制，``.py`` / ``.md`` 必须跳过。"""
    src = tmp_path / "src"
    src.mkdir()
    key = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))["key"]
    manifest = {"manifest_version": 3, "name": "t", "version": "1.2.3", "key": key}
    (src / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (src / "background.js").write_text("// bg", encoding="utf-8")
    (src / "harness.py").write_text("print(1)", encoding="utf-8")
    (src / "NOTES.md").write_text("# notes", encoding="utf-8")
    return src


def test_deploy_extension_copies_only_extension_files(
    tmp_path: Path, fake_source: Path
) -> None:
    dest = tmp_path / "installed"

    result = installer.deploy_extension(dest=dest, source=fake_source)

    assert {p.name for p in dest.iterdir()} == {"manifest.json", "background.js"}
    assert result["version"] == "1.2.3"
    assert result["extension_id"] == installer.EXTENSION_ID
    assert result["files"] == ["background.js", "manifest.json"]


def test_deploy_extension_overwrites_on_upgrade(tmp_path: Path, fake_source: Path) -> None:
    dest = tmp_path / "installed"
    installer.deploy_extension(dest=dest, source=fake_source)
    manifest_file = fake_source / "manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest["version"] = "1.2.4"
    manifest_file.write_text(json.dumps(manifest), encoding="utf-8")

    result = installer.deploy_extension(dest=dest, source=fake_source)

    assert result["version"] == "1.2.4"
    deployed = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
    assert deployed["version"] == "1.2.4"


def test_deploy_extension_rejects_key_mismatch(tmp_path: Path, fake_source: Path) -> None:
    """key 变了还照抄，扩展 ID 就会漂移，host 的 allowed_origins 立刻失效。"""
    manifest_file = fake_source / "manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    del manifest["key"]
    manifest_file.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="key"):
        installer.deploy_extension(dest=tmp_path / "installed", source=fake_source)


def test_extension_status_flags_a_stale_deploy(
    tmp_path: Path, fake_source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest = tmp_path / "installed"
    installer.deploy_extension(dest=dest, source=fake_source)
    monkeypatch.setattr(installer, "extension_install_dir", lambda: dest)
    monkeypatch.setattr(installer, "extension_source_dir", lambda: fake_source)

    fresh = installer.extension_status()
    assert fresh["in_sync"] is True
    assert fresh["version"] == fresh["source_version"] == "1.2.3"

    manifest_file = fake_source / "manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest["version"] = "1.2.4"
    manifest_file.write_text(json.dumps(manifest), encoding="utf-8")

    stale = installer.extension_status()
    assert stale["in_sync"] is False
    assert stale["version"] == "1.2.3"
    assert stale["source_version"] == "1.2.4"


def test_extension_status_detects_content_drift_with_same_version(
    tmp_path: Path, fake_source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """只比版本号会漏报：内容改了但忘升 version，部署就是旧的。"""
    dest = tmp_path / "installed"
    installer.deploy_extension(dest=dest, source=fake_source)
    monkeypatch.setattr(installer, "extension_install_dir", lambda: dest)
    monkeypatch.setattr(installer, "extension_source_dir", lambda: fake_source)

    (fake_source / "background.js").write_text("// changed", encoding="utf-8")

    state = installer.extension_status()

    assert state["version"] == state["source_version"] == "1.2.3"
    assert state["in_sync"] is False
    assert state["installed_fingerprint"] != state["source_fingerprint"]


def test_extension_status_without_deploy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(installer, "extension_install_dir", lambda: tmp_path / "absent")

    state = installer.extension_status()

    assert state["installed"] is False
    assert state["version"] is None
    assert state["in_sync"] is False


def test_extension_source_dir_points_at_a_real_manifest() -> None:
    assert (installer.extension_source_dir() / "manifest.json").is_file()


def test_host_executable_is_the_sibling_of_the_running_interpreter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Chrome spawns the host named in the manifest, so it must be the one that
    ships next to whatever is running.

    In a source checkout that is ``.venv/Scripts``; in the portable package it is
    the directory holding ``elementrpa.exe``. Both fall out of the same rule,
    which is why a frozen build needs no special case — but nothing else pins
    that rule down, so it is asserted here.
    """
    host = tmp_path / installer.HOST_EXE_NAME
    host.write_text("", encoding="utf-8")
    monkeypatch.setattr(installer.sys, "executable", str(tmp_path / "elementrpa.exe"))

    assert installer.host_executable() == host


def test_host_executable_explains_itself_when_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(installer.sys, "executable", str(tmp_path / "elementrpa.exe"))

    with pytest.raises(FileNotFoundError) as excinfo:
        installer.host_executable()

    # 提示必须给出下一步动作，而不是只报路径不存在
    assert "uv sync" in str(excinfo.value)

