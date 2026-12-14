"""UIPI boundary: refuse elevated windows instead of clicking into the void (DESIGN §17.4).

Windows silently drops input aimed at a higher-integrity window, which looks
exactly like "the app ignored my click". The driver must say so up front.
"""

from __future__ import annotations

import os
import sys

import pytest

from elementrpa.core.errors import PrivilegeRequired
from elementrpa.drivers import desktop as desktop_mod
from elementrpa.drivers.desktop import (
    INTEGRITY_LEVELS,
    DesktopDriver,
    Rect,
    WindowInfo,
    integrity_level,
)

TARGET_PID = 4242


def _info(pid: int = TARGET_PID, title: str = "目标窗口") -> WindowInfo:
    return WindowInfo(
        handle=1, pid=pid, title=title, class_name="SomeClass", rect=Rect(0, 0, 10, 10)
    )


def _levels(monkeypatch: pytest.MonkeyPatch, target: int) -> None:
    """Force the target level while keeping this process at medium."""
    mapping = {TARGET_PID: (target, INTEGRITY_LEVELS.get(target, "RID"))}
    monkeypatch.setattr(
        desktop_mod, "integrity_level", lambda pid: mapping.get(pid, (8192, "中完整性"))
    )


# ------------------------------------------------------------------ the API


@pytest.mark.skipif(sys.platform != "win32", reason="完整性级别是 Windows 概念")
def test_own_process_has_a_known_integrity_level() -> None:
    level = integrity_level(os.getpid())
    assert level is not None
    assert level[0] in INTEGRITY_LEVELS


def test_unreadable_process_returns_none() -> None:
    assert integrity_level(-1) is None


# --------------------------------------------------------------- the policy


def test_elevated_target_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _levels(monkeypatch, 12288)

    with pytest.raises(PrivilegeRequired) as info:
        DesktopDriver._ensure_privilege(_info())

    message = str(info.value)
    assert "管理员" in message
    assert "不做提权" in message
    assert "同等权限" in message


def test_same_level_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    _levels(monkeypatch, 8192)
    DesktopDriver._ensure_privilege(_info())  # must not raise


def test_lower_level_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    _levels(monkeypatch, 4096)
    DesktopDriver._ensure_privilege(_info())


def test_unknown_level_does_not_block(monkeypatch: pytest.MonkeyPatch) -> None:
    """A token we cannot read must not lock users out of normal windows."""
    monkeypatch.setattr(desktop_mod, "integrity_level", lambda pid: None)
    DesktopDriver._ensure_privilege(_info())


def test_missing_pid_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    _levels(monkeypatch, 12288)
    DesktopDriver._ensure_privilege(_info(pid=0))
