"""Native messaging 帧编解码（DESIGN.md §20.4）。"""

from __future__ import annotations

import io
import json
import struct

import pytest

from elementrpa.native.frames import (
    MAX_FRAME_BYTES,
    FrameError,
    encode,
    read_frame,
    write_frame,
)


def test_round_trip_keeps_unicode() -> None:
    stream = io.BytesIO()
    write_frame(stream, {"cmd": "input", "text": "中文-42"})
    stream.seek(0)
    assert read_frame(stream) == {"cmd": "input", "text": "中文-42"}


def test_frame_layout_is_length_prefix_then_utf8() -> None:
    payload = {"ok": True}
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    frame = encode(payload)

    assert frame[:4] == struct.pack("<I", len(body))
    assert frame[4:] == body


def test_clean_eof_returns_none() -> None:
    assert read_frame(io.BytesIO(b"")) is None


def test_truncated_body_is_an_error() -> None:
    stream = io.BytesIO(struct.pack("<I", 10) + b'{"a":')
    with pytest.raises(FrameError, match="截断"):
        read_frame(stream)


def test_truncated_header_is_an_error() -> None:
    with pytest.raises(FrameError, match="帧头"):
        read_frame(io.BytesIO(b"\x01\x02"))


def test_zero_length_frame_is_an_error() -> None:
    with pytest.raises(FrameError, match="空帧"):
        read_frame(io.BytesIO(struct.pack("<I", 0)))


def test_oversized_frame_is_refused_before_writing() -> None:
    big = "x" * (MAX_FRAME_BYTES + 10)
    with pytest.raises(FrameError, match="帧太大"):
        encode({"text": big})


def test_oversized_header_is_refused_when_reading() -> None:
    with pytest.raises(FrameError, match="超过上限"):
        read_frame(io.BytesIO(struct.pack("<I", MAX_FRAME_BYTES + 1)))


def test_invalid_json_is_reported_not_swallowed() -> None:
    body = b"{not json}"
    stream = io.BytesIO(struct.pack("<I", len(body)) + body)
    with pytest.raises(FrameError, match="JSON"):
        read_frame(stream)


def test_non_object_frame_is_rejected() -> None:
    body = b'["a"]'
    stream = io.BytesIO(struct.pack("<I", len(body)) + body)
    with pytest.raises(FrameError, match="JSON 对象"):
        read_frame(stream)
