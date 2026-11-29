"""elementrpa — generic RPA element library and unified action layer.

Public surface (v0, browser support):

- :class:`RPA` — script entry point (click / input / read / query / goto)
- :class:`ElementLibrary` — YAML element library loader
- models / errors / action result types
"""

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

__version__ = "0.1.0"
