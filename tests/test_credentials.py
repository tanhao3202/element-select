"""DPAPI credential store (DESIGN.md §17).

Two properties matter: the secret survives a round-trip, and **neither the name
nor the value** shows up as plaintext in the file — a store that encrypts only
the value still leaks which systems the machine talks to.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from elementrpa.core.credentials import (
    PATH_ENV,
    CredentialStore,
    default_path,
)
from elementrpa.core.errors import (
    CredentialMissing,
    CredentialUnavailable,
)

# DPAPI 只在 Windows 上存在（Linux CI 跳过；Windows 矩阵继续覆盖）：
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI 仅在 Windows 可用")


@pytest.fixture()
def store(tmp_path: Path) -> CredentialStore:
    return CredentialStore(tmp_path / "credentials.dat")


def test_missing_store_reads_as_empty(store: CredentialStore) -> None:
    assert store.names() == []
    assert store.has("nope") is False
    assert not store.path.exists(), "reading must not create the file"


def test_set_and_get_round_trip(store: CredentialStore) -> None:
    assert store.set("erp_pwd", "p@ss中文") is False  # not a replacement
    assert store.require("erp_pwd") == "p@ss中文"
    assert store.names() == ["erp_pwd"]
    assert store.has("erp_pwd") is True


def test_replacing_reports_it(store: CredentialStore) -> None:
    store.set("erp_pwd", "old")
    assert store.set("erp_pwd", "new") is True
    assert store.require("erp_pwd") == "new"


def test_file_hides_names_and_values(store: CredentialStore) -> None:
    store.set("erp_pwd", "sup3r-secret")
    raw = store.path.read_bytes()

    assert b"erp_pwd" not in raw
    assert b"sup3r-secret" not in raw


def test_unknown_name_lists_what_exists(store: CredentialStore) -> None:
    store.set("erp_user", "u")

    with pytest.raises(CredentialMissing) as info:
        store.require("erp_pwd")

    message = str(info.value)
    assert "erp_pwd" in message
    assert "erp_user" in message  # what does exist
    assert "cred set erp_pwd" in message  # the fix


def test_invalid_name_is_rejected(store: CredentialStore) -> None:
    with pytest.raises(CredentialUnavailable, match="凭据名非法"):
        store.set("erp-pwd", "x")


def test_empty_secret_is_rejected(store: CredentialStore) -> None:
    with pytest.raises(CredentialUnavailable, match="密码不能为空"):
        store.set("erp_pwd", "")


def test_remove_reports_whether_it_existed(store: CredentialStore) -> None:
    store.set("erp_pwd", "x")
    assert store.remove("erp_pwd") is True
    assert store.remove("erp_pwd") is False
    assert store.names() == []


def test_corrupt_file_is_reported(store: CredentialStore) -> None:
    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.path.write_bytes(b"not a dpapi blob")

    with pytest.raises(CredentialUnavailable, match="无法解密"):
        store.names()


def test_default_path_follows_the_env_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "portable.dat"
    monkeypatch.setenv(PATH_ENV, str(target))
    assert default_path() == target


def test_default_path_lands_under_local_app_data(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv(PATH_ENV, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    path = default_path()
    assert path == tmp_path / "elementRPA" / "credentials.dat"
