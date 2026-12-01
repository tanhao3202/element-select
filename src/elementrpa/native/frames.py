"""Length-prefixed JSON frames used by Chrome native messaging (DESIGN.md §20.4).

One codec, three users: the host's stdio, the host's named-pipe client, and the
driver's named-pipe server. Keeping it in one place is what stops the two ends
from drifting (the HTTP-bridge era already showed how a small mismatch turns into
"silently 0 matches" instead of an error).
"""

from __future__ import annotations

import json
import struct
from typing import Any, BinaryIO

#: Chrome rejects a message larger than 1 MiB in either direction.
MAX_FRAME_BYTES = 1024 * 1024

_LENGTH = struct.Struct("<I")


class FrameError(RuntimeError):
    """A frame could not be encoded or decoded (bad length, bad JSON, too big)."""


def encode(payload: dict[str, Any], *, limit: int = MAX_FRAME_BYTES) -> bytes:
    """Encode one frame: 4-byte little-endian length + UTF-8 JSON.

    Args:
        payload: JSON-serialisable dictionary.
        limit: Maximum body size in bytes.

    Returns:
        The complete frame, ready to write.

    Raises:
        FrameError: The body is larger than ``limit``.
    """
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(body) > limit:
        raise FrameError(
            f"帧太大：{len(body)} 字节，上限 {limit}（Chrome native messaging 的限制）"
        )
    return _LENGTH.pack(len(body)) + body


def write_frame(stream: BinaryIO, payload: dict[str, Any]) -> None:
    """Write one frame and flush (Chrome reads as soon as bytes arrive)."""
    stream.write(encode(payload))
    stream.flush()


def read_frame(stream: BinaryIO) -> dict[str, Any] | None:
    """Read one frame.

    Args:
        stream: Binary stream positioned at a frame boundary.

    Returns:
        The decoded dictionary, or ``None`` on a clean EOF (peer closed).

    Raises:
        FrameError: Truncated frame, empty frame, oversized frame, or bad JSON.
    """
    header = _read_exact(stream, 4)
    if not header:
        return None
    if len(header) < 4:
        raise FrameError(f"帧头被截断：只读到 {len(header)} 字节（应为 4）")
    (length,) = _LENGTH.unpack(header)
    if length == 0:
        raise FrameError("空帧（length=0）")
    if length > MAX_FRAME_BYTES:
        raise FrameError(f"帧头声明 {length} 字节，超过上限 {MAX_FRAME_BYTES}")
    body = _read_exact(stream, length)
    if len(body) < length:
        raise FrameError(f"帧被截断：声明 {length} 字节，实际 {len(body)}")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FrameError(f"帧不是合法 JSON：{exc}") from exc
    if not isinstance(payload, dict):
        raise FrameError(f"帧必须是 JSON 对象，收到 {type(payload).__name__}")
    return payload


def _read_exact(stream: BinaryIO, size: int) -> bytes:
    """Read up to ``size`` bytes; a short result means the peer closed."""
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)
