"""elementrpa — generic RPA element library and unified action layer.

Public surface (v0, browser support):

- :class:`RPA` — script entry point (click / input / read / query / goto)
- :class:`ElementLibrary` — YAML element library loader
- models / errors / action result types
"""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version
from pathlib import Path

from elementrpa.actions.api import RPA
from elementrpa.core.errors import (
    ActionFailed,
    ContextGone,
    DuplicateName,
    ElementRPAError,
    EnvironmentMismatch,
    LibraryError,
    LocateTimeout,
    TargetNotFound,
)
from elementrpa.core.models import (
    BrowserContext,
    Capture,
    Engine,
    Expect,
    Kind,
    Strategy,
    Target,
)
from elementrpa.core.result import ActionResult
from elementrpa.drivers.browser import BrowserCollection, BrowserDriver, BrowserHandle
from elementrpa.library.library import ElementLibrary

__all__ = [
    "RPA",
    "ActionFailed",
    "ActionResult",
    "BrowserCollection",
    "BrowserContext",
    "BrowserDriver",
    "BrowserHandle",
    "Capture",
    "ContextGone",
    "DuplicateName",
    "ElementLibrary",
    "ElementRPAError",
    "Engine",
    "EnvironmentMismatch",
    "Expect",
    "Kind",
    "LibraryError",
    "LocateTimeout",
    "Strategy",
    "Target",
    "TargetNotFound",
]

def _resolve_version(marker: Path | None = None) -> str:
    """Version string: bundled marker first, then package metadata.

    The marker exists because ``importlib.metadata`` keys off the **directory
    name** (``element_select_rpa-0.7.0.dist-info``), and a portable upgrade
    overwrites files without deleting anything — so the old version's directory
    survives and ``version()`` can keep returning it. A fixed-name file is
    overwritten in place, so it always holds the running build's version.

    Args:
        marker: Override for the bundled marker path (tests).
    """
    if marker is None:
        marker = Path(__file__).with_name("_version.txt")
    try:
        if marker.is_file():
            bundled = marker.read_text(encoding="utf-8").strip()
            if bundled:
                return bundled
    except OSError:  # 未打包 / 只读介质 / 编码异常都退回 metadata
        pass
    try:
        return _pkg_version("element-select-rpa")
    except PackageNotFoundError:  # 直接跑源码、包未安装时的兜底
        return "0.0.0+unknown"


__version__ = _resolve_version()
