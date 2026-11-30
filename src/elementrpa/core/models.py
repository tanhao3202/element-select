"""Core data models for element targets (docs/DESIGN.md §1~§4)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Kind(str, Enum):
    """Library kind — drives which driver resolves the target."""

    BROWSER = "browser"
    DESKTOP = "desktop"
    IMAGE = "image"


class Expect(str, Enum):
    """Match semantics: a single element or a collection (DESIGN.md §5.1)."""

    ONE = "one"
    MANY = "many"


class Engine(str, Enum):
    """Locator engines, ordered by author preference (semantic first).

    Browser engines come first; the ``uia_*`` block is desktop-only
    (DESIGN §3) and is ignored by the browser driver.
    """

    ROLE = "role"
    TEXT = "text"
    LABEL = "label"
    PLACEHOLDER = "placeholder"
    CSS = "css"
    XPATH = "xpath"
    TEST_ID = "test_id"
    IMAGE = "image"
    # Desktop (UIA) engines — DESIGN §3
    AUTOMATION_ID = "uia_automation_id"
    UIA_NAME = "uia_name"
    CLASS_NAME = "uia_class_name"
    CONTROL_TYPE = "uia_control_type"
    UIA_PATH = "uia_path"


class MatchMode(str, Enum):
    """How a strategy value is compared against the page (DESIGN.md §5.2).

    ``None`` (not set) keeps the engine's native behaviour, which is why the
    field is optional — existing library records keep working unchanged.
    """

    EXACT = "exact"
    CONTAINS = "contains"
    REGEX = "regex"
    GLOB = "glob"


class ParamSpec(BaseModel):
    """Declaration of one runtime parameter used by ``{{name}}`` placeholders."""

    model_config = ConfigDict(extra="allow")

    name: str
    label: str | None = None
    default: Any | None = None
    example: str | None = None
    required: bool = True
    description: str | None = None

    @model_validator(mode="after")
    def _check_name(self) -> ParamSpec:
        """Reject names that cannot appear inside ``{{...}}``.

        Raises:
            ValueError: When the name is empty or contains illegal characters.
        """
        if not self.name or not self.name.replace("_", "").isalnum():
            raise ValueError(f"invalid parameter name: {self.name!r}")
        return self


class Capture(BaseModel):
    """Capture provenance recorded by the picker on element creation."""

    model_config = ConfigDict(extra="allow")

    screenshot: str | None = None
    app_version: str | None = None
    captured_at: datetime | None = None
    note: str | None = None


class BrowserContext(BaseModel):
    """Scope constraints for browser targets.

    Attributes:
        url_pattern: Scope captured by the picker (``scheme://host/path``); when
            set and ``strict_url`` is true, the driver refuses to act on a
            different page (see :class:`~elementrpa.core.errors.ContextMismatch`).
        strict_url: Disable the URL guard for intentionally cross-page targets.
        frame_path: iframe selectors from outermost to innermost. A string is
            split on ``>`` (e.g. ``"#outer > iframe.inner"``); a list is used
            as-is.
        shadow_host_path: Reserved for shadow-DOM hosts (not enforced yet).
    """

    model_config = ConfigDict(extra="allow")

    url_pattern: str | None = None
    strict_url: bool = True
    frame_path: str | list[str] | None = None
    shadow_host_path: str | None = None

    @property
    def frame_selectors(self) -> list[str]:
        """Normalise ``frame_path`` into a selector list (outermost first)."""
        raw = self.frame_path
        if raw is None:
            return []
        if isinstance(raw, str):
            return [part.strip() for part in raw.split(">") if part.strip()]
        return [str(part).strip() for part in raw if str(part).strip()]


class Strategy(BaseModel):
    """One locator strategy in the chain (tried in order, first hit wins)."""

    model_config = ConfigDict(extra="allow")

    engine: Engine
    value: Any | None = None
    ref: str | None = None
    threshold: float | None = None
    match: MatchMode | None = None

    @model_validator(mode="after")
    def _check_payload(self) -> Strategy:
        """Ensure each engine carries the payload it needs.

        Raises:
            ValueError: When ``image`` lacks ``ref`` or other engines lack ``value``.
        """
        if self.engine is Engine.IMAGE:
            if not self.ref:
                raise ValueError("image strategy requires 'ref' (target id of the image library)")
        elif self.value is None:
            raise ValueError(f"strategy engine '{self.engine.value}' requires 'value'")
        return self


class Target(BaseModel):
    """A locatable target stored as one YAML file (DESIGN.md §1)."""

    model_config = ConfigDict(extra="allow")

    id: str
    name: str
    kind: Kind
    expect: Expect = Expect.ONE
    created_at: datetime | None = None
    tags: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    capture: Capture | None = None
    context: BrowserContext | None = None
    app: dict[str, Any] | None = None
    sap: dict[str, Any] | None = None
    params: list[ParamSpec] = Field(default_factory=list)
    strategies: list[Strategy] = Field(default_factory=list)

    @property
    def strategy_summary(self) -> list[str]:
        """Return a compact human-readable view of the strategy chain."""
        return [
            f"{s.engine.value}:{s.ref or s.value}"
            for s in self.strategies
        ]
