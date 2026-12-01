"""Chrome native messaging (PROD-02, DESIGN.md §20).

``frames`` 是唯一的帧编解码；``pipe`` 是驱动 ↔ host 的传输；``host`` 是 Chrome
拉起的那个进程；``install`` 负责注册到当前用户注册表。
"""

from __future__ import annotations

from elementrpa.native.frames import (
    MAX_FRAME_BYTES,
    FrameError,
    read_frame,
    write_frame,
)
from elementrpa.native.install import EXTENSION_ID, HOST_NAME
from elementrpa.native.pipe import (
    PIPE_TO_DRIVER,
    PIPE_TO_HOST,
    PipeBusy,
    PipeClient,
    PipeServer,
    PipeTimeout,
)

__all__ = [
    "EXTENSION_ID",
    "HOST_NAME",
    "MAX_FRAME_BYTES",
    "PIPE_TO_DRIVER",
    "PIPE_TO_HOST",
    "FrameError",
    "PipeBusy",
    "PipeClient",
    "PipeServer",
    "PipeTimeout",
    "read_frame",
    "write_frame",
]
