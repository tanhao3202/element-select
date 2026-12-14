"""驱动 ↔ host 的命名管道（DESIGN.md §20.4.1）。

不去连真 Chrome：起一个 server，再用一个线程扮演 host（连管道 → 读一帧 →
回一帧）。两条半双工管道的行为（并发读写不互相串行）正是这里要钉住的。
"""

from __future__ import annotations

import sys
import threading
import time
import uuid

import pytest

# Windows 命名管道只在 win32 上存在（Linux CI 直接跳过）：
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="命名管道仅在 Windows 可用")

from elementrpa.native.pipe import PipeBusy, PipeClient, PipeServer, PipeTimeout


def _base() -> str:
    return rf"\\.\pipe\elementrpa-test-{uuid.uuid4().hex[:8]}"


@pytest.fixture()
def server() -> PipeServer:
    instance = PipeServer(_base()).start()
    try:
        yield instance
    finally:
        instance.stop()


def test_request_round_trip(server: PipeServer) -> None:
    """server 写 → host 读 → host 回 → server 收到（双向同时活着）。"""

    def host() -> None:
        client = PipeClient(server.base)
        assert client.connect(deadline_s=5.0, interval_s=0.05)
        try:
            message = client.read_frame()
            assert message is not None
            client.write_frame(
                {"id": message["id"], "result": {"ok": True, "echo": message["cmd"]}}
            )
        finally:
            client.close()

    thread = threading.Thread(target=host, daemon=True)
    thread.start()
    assert server.wait_for_client(timeout=5.0)

    result = server.request("find", {"strategy": {"engine": "css"}}, timeout=5.0)

    assert result == {"ok": True, "echo": "find"}
    thread.join(5.0)


def test_second_server_on_the_same_pipe_is_refused() -> None:
    """两个驱动不能共用一个管道（理由同 10048：静默共用比报错难查得多）。"""
    base = _base()
    first = PipeServer(base).start()
    try:
        with pytest.raises(PipeBusy):
            PipeServer(base).start()
    finally:
        first.stop()


def test_request_times_out_when_no_host_answers(server: PipeServer) -> None:
    def silent_host() -> None:
        client = PipeClient(server.base)
        assert client.connect(deadline_s=5.0, interval_s=0.05)
        time.sleep(1.0)
        client.close()

    threading.Thread(target=silent_host, daemon=True).start()
    assert server.wait_for_client(timeout=5.0)

    with pytest.raises(PipeTimeout):
        server.request("info", timeout=0.3)


def test_timeout_kicks_a_silent_client_so_a_new_one_can_attach() -> None:
    """陈旧 host 占着管道却不回应：超时后断开它，新 host 必须能接上。

    复现现场：Chrome 已关闭，旧 host 还在等驱动发消息（连上从不读）。
    ``request`` 超时后应主动断开该客户端（``kicks == 1``），让下一个
    host 的 ``connect`` 能成功并正常应答。
    """
    base = _base()
    server = PipeServer(base).start()
    try:
        stale = PipeClient(base)
        assert stale.connect(deadline_s=3.0, interval_s=0.05)

        with pytest.raises(PipeTimeout):
            server.request("info", timeout=0.4)

        assert server.kicks == 1

        fresh = PipeClient(base)
        assert fresh.connect(deadline_s=3.0, interval_s=0.05)

        def responder() -> None:
            message = fresh.read_frame()
            assert message is not None
            fresh.write_frame({"id": message["id"], "result": {"ok": True}})

        thread = threading.Thread(target=responder, daemon=True)
        thread.start()
        assert server.request("info", timeout=3.0) == {"ok": True}
        thread.join(timeout=3)
        fresh.close()
        stale.close()
    finally:
        server.stop()

