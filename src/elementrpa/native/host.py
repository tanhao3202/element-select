"""Chrome native-messaging host: a thin relay between Chrome and the driver.

Chrome launches this process and talks to it over stdin/stdout (length-prefixed
JSON). The driver is a *different* process, so the host attaches to the driver's
named pipes and passes frames through **verbatim**: it does not know any command
names, does not cache results, and never writes anything but frames to stdout
(a stray ``print`` corrupts the channel — that is why all logging goes to a file).

Usage (Chrome runs this by itself; the CLI is only for debugging):

    elementrpa-native-host            # normal: Chrome passes the origin as argv[1]
    elementrpa-native-host --log -    # log to stderr instead of the default file
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from pathlib import Path
from typing import IO

from elementrpa.native import frames
from elementrpa.native.pipe import PipeClient


def default_log_path() -> Path:
    """``%LOCALAPPDATA%\\elementRPA\\native\\host.log`` (never stdout)."""
    base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    return base / "elementRPA" / "native" / "host.log"


def _logger(stream: IO[str] | None) -> object:
    """Return ``log(message)`` writing to ``stream`` (None = drop)."""

    def log(message: str) -> None:
        if stream is None:
            return
        try:
            stream.write(f"{time.strftime('%H:%M:%S')} {message}\n")
            stream.flush()
        except Exception:  # noqa: BLE001 - logging must never break the relay
            return

    return log


def main(argv: list[str] | None = None) -> int:
    """Run the relay until Chrome closes the port or the driver goes away.

    Args:
        argv: Command-line arguments (defaults to ``sys.argv[1:]``). Chrome passes
            the calling extension's origin as the first argument, so unknown
            positionals are ignored on purpose.

    Returns:
        Process exit code (0 = clean shutdown).
    """
    parser = argparse.ArgumentParser(prog="elementrpa-native-host", add_help=False)
    parser.add_argument("--pipe", default=None, help="管道名前缀（测试用）")
    parser.add_argument("--log", default=None, help="日志文件；'-' 表示 stderr")
    parser.add_argument("--connect-timeout", type=float, default=120.0)
    args, _unknown = parser.parse_known_args(argv)

    if args.log == "-":
        log = _logger(sys.stderr)
    elif args.log:
        path = Path(args.log)
        path.parent.mkdir(parents=True, exist_ok=True)
        log = _logger(path.open("a", encoding="utf-8"))
    else:
        path = default_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        log = _logger(path.open("a", encoding="utf-8"))

    log(f"start pid={os.getpid()} argv={argv!r}")
    client = PipeClient(args.pipe)
    if not client.connect(deadline_s=args.connect_timeout):
        log("driver pipe not found (driver not running?) — exit")
        return 1
    log("driver pipe connected")

    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    stop = threading.Event()

    def chrome_to_driver() -> None:
        while not stop.is_set():
            try:
                message = frames.read_frame(stdin)
            except frames.FrameError as exc:
                log(f"bad frame from Chrome: {exc}")
                break
            if message is None:
                break
            try:
                client.write_frame(message)
            except Exception as exc:  # noqa: BLE001 - pipe died, stop cleanly
                log(f"write to driver failed: {exc}")
                break
        stop.set()

    reader = threading.Thread(target=chrome_to_driver, daemon=True)
    reader.start()
    try:
        while not stop.is_set():
            message = client.read_frame()
            if message is None:
                break
            frames.write_frame(stdout, message)
    except (frames.FrameError, OSError) as exc:
        log(f"relay stopped: {exc}")
    finally:
        stop.set()
        client.close()
        log("exit")
    return 0


if __name__ == "__main__":  # pragma: no cover - module entry
    raise SystemExit(main())
