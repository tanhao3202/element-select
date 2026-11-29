"""Core layer: models, errors, parameter rendering, action result."""

from elementrpa.core.errors import (
    ActionFailed,
    ContextGone,
    DuplicateName,
    ElementRPAError,
    EnvironmentMismatch,
    LibraryError,
    LocateTimeout,
    MissingParam,
    TargetNotFound,
)
from elementrpa.core.models import (
    BrowserContext,
    Capture,
    Engine,
    Expect,
    Kind,
    MatchMode,
    ParamSpec,
    Strategy,
    Target,
)
from elementrpa.core.render import (
    placeholders_in,
    render_target,
    target_placeholders,
    undeclared_params,
)
from elementrpa.core.result import ActionResult

__all__ = [
    "ActionFailed",
    "ActionResult",
    "BrowserContext",
    "Capture",
    "ContextGone",
    "DuplicateName",
    "ElementRPAError",
    "Engine",
    "EnvironmentMismatch",
    "Expect",
    "Kind",
    "LibraryError",
    "LocateTimeout",
    "MatchMode",
    "MissingParam",
    "ParamSpec",
    "Strategy",
    "Target",
    "TargetNotFound",
    "placeholders_in",
    "render_target",
    "target_placeholders",
    "undeclared_params",
]
