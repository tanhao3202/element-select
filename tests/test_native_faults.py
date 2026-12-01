"""S3 故障用例（DESIGN.md §20.6 / §20.7）：三种 native 专属故障各一条。

三者的**修法完全不同**，所以异常类型与文案必须分得开：

* **没注册 host** → ``ContextGone`` + 「`native install` → 重启 Chrome → `native info`」三步；
* **扩展 ID 不符** → Chrome 只把 ``forbidden`` 报给扩展，驱动侧看不到，只能靠 manifest
  两侧的一致性守卫在发布前抓住（这条用例不连 Chrome，验的是"两边指向同一个 ID"）；
* **host 崩溃** → ``ContextGone`` 而不是 ``BridgeTimeout``——前者重开 Chrome，后者等扩展回话。

前两条用**真命名管道**跑（起 server、不接 host / 接上一个立刻崩的假 host），
管道名随机，免得撞上本机真实 Chrome 正在用的那条。
"""

from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path

import pytest

pytest.importorskip("win32file", reason="native messaging 只有 Windows 实现")

from elementrpa.core.errors import ContextGone
from elementrpa.extension.bridge import BridgeTimeout
from elementrpa.native import install as installer
from elementrpa.native.client import NativeMessagingClient
from elementrpa.native.pipe import PipeClient, PipeServer

EXT = Path(__file__).resolve().parents[1] / "poc" / "browser_ext"


def _base() -> str:
    return rf"\\.\pipe\elementrpa-fault-{uuid.uuid4().hex[:8]}"


def test_missing_host_registration_reports_the_three_fixes() -> None:
    """故障 1：`native install` 没跑过（或跑完没重启 Chrome）。

    驱动这边只看到"管道起来了但没人连"——Chrome 的
    ``Specified native messaging host not found`` 只写给扩展，驱动永远拿不到。
    所以文案必须自带修法，否则用户只看到一句"超时"。
    """
    server = PipeServer(_base()).start()
    try:
        client = NativeMessagingClient(server=server, connect_timeout_s=0.2)

        with pytest.raises(ContextGone) as excinfo:
            client.send("find")

        message = str(excinfo.value)
        assert "native install" in message
        assert "chrome://extensions" in message
        assert "native info" in message
    finally:
        server.stop()


def test_host_manifest_allows_exactly_the_shipped_extension() -> None:
    """故障 2：扩展 ID 与 ``allowed_origins`` 不符 → Chrome 报 forbidden。

    这条故障**无法在驱动侧观测**（错误发生在 Chrome 把 port 交给扩展的那一刻），
    所以唯一可靠的防线是发布前的静态一致性：扩展 `key` 派生的 ID 必须等于
    host manifest 允许的那个。
    """
    key = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))["key"]
    derived = installer.extension_id_from_key(key)
    allowed = installer.build_manifest(Path("host.exe"))["allowed_origins"]

    assert derived == installer.EXTENSION_ID
    assert allowed == [f"chrome-extension://{derived}/"], (
        "host manifest 允许的 ID 与扩展 key 派生的 ID 不一致："
        "Chrome 会报 Access to the specified native messaging host is forbidden"
    )


def test_host_crash_mid_command_is_context_gone_not_timeout() -> None:
    """故障 3：host 收到命令后崩溃（不回结果、直接退出）。

    必须归为 ``ContextGone``：修法是重开 Chrome；如果误报成 ``BridgeTimeout``，
    用户会去等一个永远不会来的回音。
    """
    server = PipeServer(_base()).start()

    def crashing_host() -> None:
        peer = PipeClient(server.base)
        assert peer.connect(deadline_s=5.0, interval_s=0.05)
        peer.read_frame()  # 吃掉请求……
        peer.close()  # ……然后崩掉，不回 result

    threading.Thread(target=crashing_host, daemon=True).start()
    client = NativeMessagingClient(server=server, connect_timeout_s=5.0)
    try:
        with pytest.raises(ContextGone) as excinfo:
            client.send("find", timeout_ms=800)

        message = str(excinfo.value)
        assert "断开" in message
        assert not isinstance(excinfo.value, BridgeTimeout)
    finally:
        server.stop()


def test_host_alive_but_silent_stays_a_timeout() -> None:
    """对照用例：host 活着只是不说话 → ``BridgeTimeout``（不是 ContextGone）。

    有这条对照，上面那条「崩溃 = ContextGone」才有意义：两者的判据是同一次
    ``PipeTimeout``，区别只在管道是否还连着。
    """
    server = PipeServer(_base()).start()

    def silent_host() -> None:
        peer = PipeClient(server.base)
        assert peer.connect(deadline_s=5.0, interval_s=0.05)
        peer.read_frame()
        threading.Event().wait(3.0)  # 活着，但一直不回
        peer.close()

    threading.Thread(target=silent_host, daemon=True).start()
    client = NativeMessagingClient(server=server, connect_timeout_s=5.0)
    try:
        with pytest.raises(BridgeTimeout):
            client.send("find", timeout_ms=600)
    finally:
        server.stop()
