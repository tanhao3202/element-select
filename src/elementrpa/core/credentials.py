"""DPAPI-backed credential store (DESIGN.md §17).

Passwords must never sit in a YAML file: the library is meant to be copied,
exported and committed. The store keeps one encrypted blob under
``%LOCALAPPDATA%`` and ties it to the current Windows user + machine, so copying
the library to another machine does **not** copy the secrets.

Example:
    >>> store = CredentialStore()
    >>> store.set("erp_pwd", "s3cret")
    >>> store.get("erp_pwd")
    's3cret'
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from elementrpa.core.errors import (
    CredentialMissing,
    CredentialUnavailable,
    ElementRPAError,
)

#: Folder created under ``%LOCALAPPDATA%`` for per-user application data.
APP_DIR = "elementRPA"

#: File name of the encrypted blob.
FILE_NAME = "credentials.dat"

#: Overrides the store location (portable installs, tests).
PATH_ENV = "ELEMENTRPA_CRED_FILE"

#: Fixed DPAPI entropy: the blob is additionally bound to this application id.
ENTROPY = b"elementrpa.credentials.v1"

#: Description stored inside the DPAPI blob (visible in diagnostics tools).
DESCRIPTION = "elementRPA credentials"

#: Credential names must fit inside ``{{creds.name}}``.
NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def default_path() -> Path:
    """Default store path: ``%LOCALAPPDATA%\\elementRPA\\credentials.dat``.

    Falls back to ``~/.elementrpa/credentials.dat`` when ``LOCALAPPDATA`` is not
    set (rare, but keeps tests and odd shells working).
    """
    override = os.environ.get(PATH_ENV)
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / ".elementrpa"
    return Path(root) / APP_DIR / FILE_NAME if base else root / FILE_NAME


def _encrypt(data: bytes) -> bytes:
    """Encrypt bytes with DPAPI (current user scope + fixed entropy)."""
    try:
        import win32crypt
    except ImportError as exc:  # pragma: no cover - pywin32 is a win32 dependency
        raise CredentialUnavailable(
            "当前平台没有 DPAPI（pywin32 不可用），凭据功能仅支持 Windows\n"
            "  → 在 Windows 上运行，或改用 vars 传值（不要把密码写进 YAML）"
        ) from exc
    return win32crypt.CryptProtectData(data, DESCRIPTION, ENTROPY, None, None, 0)


def _decrypt(blob: bytes) -> bytes:
    """Decrypt a DPAPI blob, mapping failures to a readable error."""
    try:
        import win32crypt

        _description, data = win32crypt.CryptUnprotectData(
            blob, ENTROPY, None, None, 0
        )
        return data
    except ImportError as exc:  # pragma: no cover - see _encrypt
        raise CredentialUnavailable("当前平台没有 DPAPI（pywin32 不可用）") from exc
    except Exception as exc:
        raise CredentialUnavailable(
            "凭据文件无法解密：它是在另一个 Windows 用户或另一台机器上创建的\n"
            f"  → 删除后重新录入：elementrpa cred set <name>（文件：{default_path()}）"
        ) from exc


class CredentialStore:
    """Name → secret mapping kept in one encrypted file.

    Args:
        path: Override the store location (defaults to :func:`default_path`).

    The file is created lazily: reading from a missing store yields an empty
    mapping, and nothing is written until :meth:`set` is called.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else default_path()

    # ------------------------------------------------------------------ read

    def names(self) -> list[str]:
        """Stored credential names, sorted (never the values)."""
        return sorted(self._load())

    def has(self, name: str) -> bool:
        """Whether ``name`` is stored."""
        return name in self._load()

    def require(self, name: str) -> str:
        """Return the secret for ``name``.

        Raises:
            CredentialMissing: The name is not stored (message lists the ones
                that are, and the command that fixes it).
        """
        data = self._load()
        if name not in data:
            raise CredentialMissing(name, list(data))
        return data[name]

    # ----------------------------------------------------------------- write

    def set(self, name: str, secret: str) -> bool:
        """Store ``secret`` under ``name``.

        Returns:
            ``True`` when an existing entry was replaced.

        Raises:
            CredentialUnavailable: The secret is empty or the name is invalid —
                a blank password that "saves fine" is worse than a loud error.
        """
        validate(name, secret)
        data = self._load()
        replaced = name in data
        data[name] = secret
        self._save(data)
        return replaced

    def remove(self, name: str) -> bool:
        """Delete ``name``; returns ``False`` when it was not there."""
        data = self._load()
        if name not in data:
            return False
        del data[name]
        self._save(data)
        return True

    # -------------------------------------------------------------- internals

    def _load(self) -> dict[str, str]:
        """Read and decrypt the store (empty when the file does not exist)."""
        if not self.path.is_file():
            return {}
        try:
            blob = self.path.read_bytes()
        except OSError as exc:
            raise CredentialUnavailable(f"凭据文件读不出来：{self.path}（{exc}）") from exc
        if not blob:
            return {}
        try:
            payload: Any = json.loads(_decrypt(blob).decode("utf-8"))
        except ElementRPAError:
            raise
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CredentialUnavailable(
                f"凭据文件内容损坏：{self.path}\n  → 删除后重新录入"
            ) from exc
        if not isinstance(payload, dict):
            raise CredentialUnavailable(f"凭据文件格式不对：{self.path}")
        return {str(key): str(value) for key, value in payload.items()}

    def _save(self, data: dict[str, str]) -> None:
        """Encrypt and write the whole store atomically."""
        blob = _encrypt(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(self.path.suffix + ".tmp")
            temp.write_bytes(blob)
            temp.replace(self.path)
        except OSError as exc:
            raise CredentialUnavailable(
                f"凭据写入失败：{self.path}（{exc}）"
            ) from exc


def validate(name: str, secret: str | None = None) -> None:
    """Reject names that cannot be referenced and empty secrets.

    Raises:
        CredentialUnavailable: On an invalid name or a blank secret.
    """
    if not NAME_PATTERN.match(name):
        raise CredentialUnavailable(
            f"凭据名非法：{name!r}（须字母或下划线开头，仅含字母数字下划线，"
            "以便写在 {{creds.name}} 里）"
        )
    if secret is not None and not secret:
        raise CredentialUnavailable("密码不能为空")
