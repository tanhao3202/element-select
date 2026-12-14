"""native host 的透传行为（真进程，无 Chrome）：stdin/stdout ↔ 管道。"""

from __future__ import annotations

import subprocess
import sys
import threading
import uuid
from pathlib import Path

import pytest

# Windows 命名管道只在 win32 上存在（Linux CI 直接跳过）：
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="命名管道仅在 Windows 可用")

from elementrpa.native import frames
from elementrpa.native.pipe import PipeServer


def test_host_relays_both_directions(tmp_path: Path) -> None:
    """驱动发一帧 → host 写到 stdout（Chrome 侧）；Chrome 回一帧 → host 转发回驱动。"""
    base = rf"\\.\pipe\elementrpa-hosttest-{uuid.uuid4().hex[:8]}"
    server = PipeServer(base).start()
    log = tmp_path / "host.log"
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "elementrpa.native.host",
            "--pipe",
            base,
            "--log",
            str(log),
            "--connect-timeout",
            "10",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert server.wait_for_client(timeout=10.0), log.read_text(encoding="utf-8", errors="replace")

        answer: dict[str, object] = {}

        def ask() -> None:
            answer.update(
                server.request("find", {"strategy": {"engine": "css", "value": "#a"}}, timeout=10.0)
            )

        asker = threading.Thread(target=ask)
        asker.start()

        assert process.stdout is not None and process.stdin is not None
        forwarded = frames.read_frame(process.stdout)
        assert forwarded is not None
        assert forwarded["cmd"] == "find"
        assert forwarded["args"] == {"strategy": {"engine": "css", "value": "#a"}}

        frames.write_frame(process.stdin, {"id": forwarded["id"], "result": {"ok": True, "count": 1}})
        asker.join(10.0)

        assert answer == {"ok": True, "count": 1}
    finally:
        process.kill()
        process.wait(timeout=10)
        server.stop()


def test_host_exits_when_the_driver_is_gone(tmp_path: Path) -> None:
    """管道没人时 host 不能赖着：连接超时后以非 0 退出（Chrome 会据此断开）。"""
    base = rf"\\.\pipe\elementrpa-hosttest-{uuid.uuid4().hex[:8]}"
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "elementrpa.native.host",
            "--pipe",
            base,
            "--log",
            str(tmp_path / "host2.log"),
            "--connect-timeout",
            "0.6",
        ],
        capture_output=True,
        timeout=30,
        check=False,
    )

    assert process.returncode == 1
    assert "driver pipe not found" in (tmp_path / "host2.log").read_text(encoding="utf-8")
