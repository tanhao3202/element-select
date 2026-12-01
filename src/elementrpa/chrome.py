"""Launch a Chrome instance that accepts CDP connections (DESIGN.md §18.5, §21).

Playwright attaches over CDP, which needs ``--remote-debugging-port``. Two
constraints make this more than a one-liner:

* **Chrome 136+ ignores the flag on the default profile.** It logs
  ``DevTools remote debugging requires a non-default data directory`` and opens
  no port at all. A dedicated ``--user-data-dir`` is mandatory — not a nicety.
* **Chrome 137+ removed ``--load-extension`` from branded builds**, so an
  extension cannot be injected on the command line either. This module only
  provides the debugging port; the extension is a separate, user-visible step.

The profile lives under :func:`elementrpa.paths.data_root` so a portable package
keeps everything beside its executable.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from elementrpa.paths import data_root

#: Port used by every doc, script and test in the project.
DEFAULT_PORT = 9222

#: Directory name (under the data root) for the debugging profile.
PROFILE_DIRNAME = "chrome-debug-profile"

_CANDIDATE_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
)


def find_chrome() -> Path:
    """Locate ``chrome.exe``.

    ``ELEMENTRPA_CHROME`` wins, which is what CI and tests use.

    Raises:
        FileNotFoundError: No candidate exists; the message lists what was tried
            so the user can set the override instead of guessing.
    """
    override = os.environ.get("ELEMENTRPA_CHROME")
    candidates = [override] if override else []
    candidates += [os.path.expandvars(path) for path in _CANDIDATE_PATHS]
    for raw in candidates:
        if raw and Path(raw).is_file():
            return Path(raw)
    tried = "\n".join(f"  · {path}" for path in candidates if path)
    raise FileNotFoundError(
        "找不到 Chrome，试过：\n"
        f"{tried}\n"
        "  → 用 ELEMENTRPA_CHROME 指定 chrome.exe 的完整路径"
    )


def debug_profile_dir() -> Path:
    """Directory of the debugging profile (beside the executable when frozen)."""
    return data_root() / PROFILE_DIRNAME


def build_args(chrome: Path, *, port: int, profile: Path) -> list[str]:
    """Command line for a debuggable instance.

    Pure on purpose: the exact flags are the whole contract here, and they are
    easy to break by "tidying up" a flag that looks redundant.
    """
    return [
        str(chrome),
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
    ]


def launch(*, port: int = DEFAULT_PORT, profile: Path | None = None) -> subprocess.Popen[bytes]:
    """Start Chrome detached and return immediately.

    Detached because this is invoked from a CLI the user expects to get their
    prompt back from, and the browser outlives it.
    """
    chrome = find_chrome()
    target = Path(profile) if profile is not None else debug_profile_dir()
    target.mkdir(parents=True, exist_ok=True)
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen(
        build_args(chrome, port=port, profile=target),
        close_fds=True,
        creationflags=flags,
    )


def port_is_open(port: int = DEFAULT_PORT, timeout_s: float = 0.5) -> bool:
    """True when the CDP endpoint answers ``/json/version``."""
    url = f"http://127.0.0.1:{port}/json/version"
    try:
        with urllib.request.urlopen(url, timeout=timeout_s) as response:
            json.loads(response.read().decode("utf-8"))
            return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def wait_for_port(port: int = DEFAULT_PORT, timeout_s: float = 15.0) -> bool:
    """Poll until the port answers or the budget runs out.

    A short timeout is enough here: Chrome opens the socket before the first
    window finishes painting, and the caller only needs "the CDP endpoint is
    reachable", not "the page has loaded".
    """
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if port_is_open(port):
            return True
        time.sleep(0.25)
    return False
