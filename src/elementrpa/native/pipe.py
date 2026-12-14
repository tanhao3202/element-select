"""Named-pipe transport between the driver and the native host (DESIGN.md §20.4.1).

Why a pipe and not a port: PROD-02 exists to get rid of "start a local HTTP server
and keep the token in sync". A pipe is scoped to the Windows user by the OS,
needs no port, and cannot be double-bound (``FILE_FLAG_FIRST_PIPE_INSTANCE``
fails loudly instead — the same lesson as the bridge's ``allow_reuse_address``).

**Why two half-duplex pipes instead of one duplex pipe** (both measured):

1. pywin32's blocking ``ConnectNamedPipe`` does not release the GIL — an idle
   accept thread froze the whole process. So instances are created in
   ``PIPE_NOWAIT`` and connected by polling, then switched back to ``PIPE_WAIT``;
2. a *synchronous* (non-overlapped) pipe handle serialises I/O: while one thread
   blocks in ``ReadFile``, ``WriteFile`` on the same handle waits for it. A
   single duplex pipe therefore deadlocks the moment both directions are live —
   which is the normal case for a relay.

Two unidirectional pipes keep every handle single-purpose (one blocks reading,
the other only writes), which is simpler than hand-rolling overlapped I/O.

Directions: the driver owns the *server*; the host (started by Chrome) is the
*client* and relays frames to its own stdin/stdout.
"""

from __future__ import annotations

import io
import json
import struct
import sys
import threading
import time
from typing import Any, Self

if sys.platform == "win32":
    import pywintypes
    import win32file
    import win32pipe
else:  # pragma: no cover - 非 Windows 仅保证包可导入；管道操作会明确报错
    pywintypes = None  # type: ignore[assignment]
    win32file = None  # type: ignore[assignment]
    win32pipe = None  # type: ignore[assignment]

from elementrpa.native import frames

#: Two halves: driver → host (``TO_HOST``) and host → driver (``TO_DRIVER``).
PIPE_TO_HOST = r"\\.\pipe\elementrpa-bridge-to-host"
PIPE_TO_DRIVER = r"\\.\pipe\elementrpa-bridge-to-driver"
#: Convenience alias kept for messages ("the pipe" is the pair).
PIPE_NAME = PIPE_TO_HOST

#: ReadFile errors that mean "the other side is gone".
_EOF_ERRORS = {109, 232, 233}  # ERROR_BROKEN_PIPE / ERROR_NO_DATA / ERROR_PIPE_NOT_CONNECTED
#: CreateFile errors worth retrying.
_BUSY_ERRORS = {2, 231}  # ERROR_FILE_NOT_FOUND, ERROR_PIPE_BUSY
_CONNECTED = 535  # ERROR_PIPE_CONNECTED
_LISTENING = 536  # ERROR_PIPE_LISTENING
_POLL_INTERVAL_S = 0.05
#: 服务端读轮询间隔；非阻塞 Peek 让超时自愈（踢掉陈旧 host）不会卡死。
_READ_POLL_S = 0.01
_LENGTH = struct.Struct("<I")

#: _try_read_frame 的两种非帧结果（用哨兵对象区分"数据未齐"与"对端关闭"）。
_PENDING = object()
_EOF = object()

if sys.platform == "win32":
    _MODE_NOWAIT = (
        win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_READMODE_BYTE | win32pipe.PIPE_NOWAIT
    )
    _MODE_WAIT = win32pipe.PIPE_READMODE_BYTE | win32pipe.PIPE_WAIT
else:  # pragma: no cover - 占位值，非 Windows 下不会走到真实管道
    _MODE_NOWAIT = 0
    _MODE_WAIT = 0


def _try_read_frame(handle: Any) -> dict[str, Any] | object:
    """非阻塞地尝试读一帧。

    管道是字节流，帧可能分段到达；只有完整一帧才 ``ReadFile`` 消费，
    未到齐返回 ``_PENDING``，对端关闭返回 ``_EOF``。这样服务端线程不会
    阻塞在同步读上，超时时才能安全地断开陈旧客户端。
    """
    try:
        _data, available, _left = win32pipe.PeekNamedPipe(handle, 0)
    except pywintypes.error as exc:
        if exc.winerror in _EOF_ERRORS:
            return _EOF
        raise
    if available < 4:
        return _PENDING
    header, _available, _left = win32pipe.PeekNamedPipe(handle, 4)
    if len(header) < 4:
        return _PENDING
    (length,) = _LENGTH.unpack(header)
    if length == 0:
        raise frames.FrameError("空帧（length=0）")
    if length > frames.MAX_FRAME_BYTES:
        raise frames.FrameError(
            f"帧头声明 {length} 字节，超过上限 {frames.MAX_FRAME_BYTES}"
        )
    total = 4 + length
    if available < total:
        return _PENDING
    _result, raw = win32file.ReadFile(handle, total)
    try:
        payload = json.loads(raw[4:].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise frames.FrameError(f"帧不是合法 JSON：{exc}") from exc
    if not isinstance(payload, dict):
        raise frames.FrameError(f"帧必须是 JSON 对象，收到 {type(payload).__name__}")
    return payload


class PipeBusy(RuntimeError):
    """Another process already owns the pipes (a second driver is running)."""


class PipeTimeout(RuntimeError):
    """The peer did not answer within the command budget."""


class _PipeRaw(io.RawIOBase):
    """Binary read side over a Win32 pipe handle (blocking reads only)."""

    def __init__(self, handle: Any) -> None:
        self._handle = handle

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        try:
            _, data = win32file.ReadFile(self._handle, len(buffer))
        except pywintypes.error as exc:
            if exc.winerror in _EOF_ERRORS:
                return 0
            raise
        buffer[: len(data)] = data
        return len(data)


def _pair(name: str | None) -> tuple[str, str]:
    """Resolve the two pipe names (a custom base name keeps tests isolated)."""
    if name is None:
        return PIPE_TO_HOST, PIPE_TO_DRIVER
    return f"{name}-to-host", f"{name}-to-driver"


def _create(name: str, *, first_instance: bool, mode: int) -> Any:
    """Create one pipe instance (``first_instance`` reserves the exclusive name)."""
    access = win32pipe.PIPE_ACCESS_DUPLEX
    if first_instance:
        access |= win32pipe.FILE_FLAG_FIRST_PIPE_INSTANCE
    return win32pipe.CreateNamedPipe(name, access, mode, 1, 65536, 65536, 0, None)


def _try_accept(handle: Any) -> bool:
    """一次非阻塞 ConnectNamedPipe 尝试（PIPE_NOWAIT 模式下立即返回）。"""
    try:
        win32pipe.ConnectNamedPipe(handle, None)
        return True
    except pywintypes.error as exc:
        # 535（已连接）算成功；LISTENING / 其他暂态都算"还没连上"，下轮再试
        return exc.winerror == _CONNECTED


def _accept_pair(out: Any, into: Any, stop: threading.Event) -> bool:
    """交替轮询两个管道，任意一端先到都能被接受。

    不能先等完 out 再等 into：断连重连时客户端按 into → out 的顺序打开，
    顺序等待会互相卡死（实测）。交替 poll 两个都是非阻塞的。
    """
    out_ok = into_ok = False
    while not stop.is_set():
        if not out_ok:
            out_ok = _try_accept(out)
        if not into_ok:
            into_ok = _try_accept(into)
        if out_ok and into_ok:
            return True
        time.sleep(_POLL_INTERVAL_S)
    return False


class PipeServer:
    """Driver side: owns both pipes, sends commands, receives results.

    Args:
        name: Unused legacy argument kept for signature stability. Both pipe
            names are fixed by :data:`PIPE_TO_HOST` / :data:`PIPE_TO_DRIVER`.
    """

    def __init__(self, name: str | None = None) -> None:
        self.base = name
        self.to_host_name, self.to_driver_name = _pair(name)
        self._out: Any = None
        self._in: Any = None
        self._connected = threading.Event()
        self._stop = threading.Event()
        self._cond = threading.Condition()
        self._write_lock = threading.Lock()
        self._pending: dict[str, threading.Event] = {}
        self._results: dict[str, dict[str, Any]] = {}
        self._counter = 0
        self._thread: threading.Thread | None = None
        self.last_error = ""
        #: 因请求超时主动断开客户端的次数（陈旧 host 自愈的观测点）
        self.kicks = 0

    # ------------------------------------------------------------- lifecycle

    def start(self) -> PipeServer:
        """Create both pipes and wait for a host to attach in the background.

        Raises:
            PipeBusy: Another driver already owns these pipes.
        """
        try:
            self._out = _create(self.to_host_name, first_instance=True, mode=_MODE_NOWAIT)
            self._in = _create(self.to_driver_name, first_instance=True, mode=_MODE_NOWAIT)
        except pywintypes.error as exc:
            self.stop()
            raise PipeBusy(
                f"管道已被占用（另一个驱动正在跑？）：{exc}"
            ) from exc
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return self

    def wait_for_client(self, timeout: float = 3.0) -> bool:
        """Block until a host attached (the extension is loaded and connected)."""
        return self._connected.wait(timeout)

    @property
    def connected(self) -> bool:
        """True while a host is attached."""
        return self._connected.is_set()

    def stop(self) -> None:
        """Stop accepting and close both pipes (idempotent)."""
        self._stop.set()
        out, self._out = self._out, None
        into, self._in = self._in, None
        with self._cond:
            self._cond.notify_all()
        for handle in (out, into):
            if handle is None:
                continue
            try:
                win32file.CloseHandle(handle)
            except pywintypes.error:
                pass

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    # -------------------------------------------------------------- protocol

    def request(
        self, cmd: str, args: dict[str, Any] | None = None, *, timeout: float = 15.0
    ) -> dict[str, Any]:
        """Send one command and block until the host returns its result.

        Args:
            cmd: Primitive name (``find`` / ``click`` / ``info`` …).
            args: Command arguments.
            timeout: Seconds to wait for the answer.

        Returns:
            The extension's response dictionary.

        Raises:
            PipeTimeout: No answer in time (host gone, or extension not responding).
        """
        with self._cond:
            self._counter += 1
            command_id = f"n{self._counter}"
            waiter = threading.Event()
            self._pending[command_id] = waiter
        try:
            self._write({"id": command_id, "cmd": cmd, "args": args or {}})
        except BaseException:
            with self._cond:
                self._pending.pop(command_id, None)
            raise
        if not waiter.wait(timeout):
            with self._cond:
                self._pending.pop(command_id, None)
            # 超时说明当前客户端不可信：陈旧 host 的典型表现就是占着管道却
            # 不回应（Chrome 已关闭，它还在等驱动发消息，直到写 Chrome 才失败）。
            # 断开它，_serve 会重新 accept，让新 host 有机会接上。
            if self._connected.is_set():
                self._kick()
            raise PipeTimeout(f"{timeout:.1f}s 内没有回音（host 还在吗？）")
        with self._cond:
            return self._results.pop(command_id)

    # ------------------------------------------------------------- internals

    def _write(self, payload: dict[str, Any]) -> None:
        handle = self._out
        if handle is None:
            raise PipeTimeout("管道已关闭")
        data = frames.encode(payload)
        with self._write_lock:
            try:
                win32file.WriteFile(handle, data)
            except pywintypes.error as exc:
                raise PipeTimeout(f"写管道失败：{exc}") from exc

    def _kick(self) -> None:
        """断开当前客户端（超时自愈路径）。

        ``_serve`` 用非阻塞 Peek 轮询而不是挂起同步读，所以这里
        ``DisconnectNamedPipe`` 不会等待未完成的 I/O（旧实现会卡死）。
        """
        with self._cond:
            self.kicks += 1
        for handle in (self._out, self._in):
            if handle is None:
                continue
            try:
                win32pipe.DisconnectNamedPipe(handle)
            except pywintypes.error:
                pass

    def _serve(self) -> None:
        out, into = self._out, self._in
        if out is None or into is None:
            return
        while not self._stop.is_set():
            if not _accept_pair(out, into, self._stop):
                return
            try:
                win32pipe.SetNamedPipeHandleState(into, _MODE_WAIT, None, None)
                win32pipe.SetNamedPipeHandleState(out, _MODE_WAIT, None, None)
            except pywintypes.error as exc:
                self.last_error = str(exc)
                return
            self._connected.set()
            try:
                while not self._stop.is_set():
                    message = _try_read_frame(into)
                    if message is _EOF:
                        break
                    if message is _PENDING:
                        time.sleep(_READ_POLL_S)
                        continue
                    self._dispatch(message)
            except (frames.FrameError, OSError, pywintypes.error) as exc:
                self.last_error = str(exc)
            finally:
                self._connected.clear()
            # 单步容错：_kick() 可能已经断开其中一端，重复断开必须忽略，
            # 否则 serve 线程退出后管道永久失效（旧实现的 return 就是这个坑）。
            for handle in (out, into):
                try:
                    win32pipe.DisconnectNamedPipe(handle)
                except pywintypes.error:
                    continue
            try:
                win32pipe.SetNamedPipeHandleState(out, _MODE_NOWAIT, None, None)
                win32pipe.SetNamedPipeHandleState(into, _MODE_NOWAIT, None, None)
            except pywintypes.error as exc:
                self.last_error = str(exc)
                return

    def _dispatch(self, message: dict[str, Any]) -> None:
        command_id = message.get("id")
        if not command_id:
            return
        result = message.get("result")
        with self._cond:
            waiter = self._pending.get(command_id)
            if waiter is None:
                return
            self._results[command_id] = (
                result if isinstance(result, dict) else {"ok": False, "error": "空结果"}
            )
        waiter.set()


class PipeClient:
    """Host side: attaches to both pipes and relays frames."""

    def __init__(self, name: str | None = None) -> None:
        self.base = name
        self.to_host_name, self.to_driver_name = _pair(name)
        self._out: Any = None
        self._in: Any = None
        self._reader: io.BufferedReader | None = None
        self._write_lock = threading.Lock()

    def connect(self, *, deadline_s: float = 120.0, interval_s: float = 0.5) -> bool:
        """Attach to both pipes, retrying while the driver has not started yet.

        Args:
            deadline_s: Give up after this many seconds.
            interval_s: Delay between attempts.

        Returns:
            True when attached.
        """
        end = time.monotonic() + deadline_s
        # 先连 to-driver（host 往驱动写），再连 to-host；服务端按同一顺序 accept。
        while time.monotonic() < end:
            self._out = self._open(self.to_driver_name)
            if self._out is not None:
                break
            time.sleep(interval_s)
        if self._out is None:
            return False
        while time.monotonic() < end:
            self._in = self._open(self.to_host_name)
            if self._in is not None:
                break
            time.sleep(interval_s)
        if self._in is None:
            return False
        self._reader = io.BufferedReader(_PipeRaw(self._in))
        return True

    def _open(self, name: str) -> Any:
        try:
            return win32file.CreateFile(
                name,
                win32file.GENERIC_READ | win32file.GENERIC_WRITE,
                0,
                None,
                win32file.OPEN_EXISTING,
                0,
                None,
            )
        except pywintypes.error as exc:
            if exc.winerror in _BUSY_ERRORS:
                return None
            raise

    def read_frame(self) -> dict[str, Any] | None:
        """Read one frame from the driver (``None`` = driver closed)."""
        if self._reader is None:
            return None
        return frames.read_frame(self._reader)

    def write_frame(self, payload: dict[str, Any]) -> None:
        """Write one frame to the driver."""
        handle = self._out
        if handle is None:
            raise PipeTimeout("管道未连接")
        data = frames.encode(payload)
        with self._write_lock:
            win32file.WriteFile(handle, data)

    def close(self) -> None:
        """Close both handles (idempotent)."""
        out, self._out = self._out, None
        into, self._in = self._in, None
        self._reader = None
        for handle in (out, into):
            if handle is None:
                continue
            try:
                win32file.CloseHandle(handle)
            except pywintypes.error:
                pass
