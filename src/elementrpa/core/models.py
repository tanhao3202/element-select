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
    #: Cross-library fallback: ``ref`` points at an ``image`` target (IMG-02).
    IMAGE = "image"
    #: In-library image matching: ``value`` holds a :class:`TemplatePayload`.
    TEMPLATE = "template"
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
    """Capture provenance recorded by the picker on element creation.

    ``dpi_scale`` / ``resolution`` / ``theme`` are the image library's
    environment fingerprint (DESIGN.md §4): a template that misses on another
    machine is almost always a DPI or theme mismatch, so the evidence is stored
    next to the template instead of being guessed later.
    """

    model_config = ConfigDict(extra="allow")

    screenshot: str | None = None
    app_version: str | None = None
    captured_at: datetime | None = None
    note: str | None = None
    dpi_scale: float | None = None
    resolution: list[int] | None = None
    theme: str | None = None
    rect: list[int] | None = None

    @model_validator(mode="after")
    def _check_rect(self) -> Capture:
        """Validate ``rect`` as ``[left, top, right, bottom]`` physical pixels.

        The grab rectangle is the image library's only positional prior
        (DESIGN.md §13.6): without it a weak template happily "matches" an
        unrelated look-alike somewhere else on screen.

        Raises:
            ValueError: When ``rect`` is not four values with right > left and
                bottom > top.
        """
        rect = self.rect
        if rect is None:
            return self
        if len(rect) != 4:
            raise ValueError(
                f"capture.rect needs [left, top, right, bottom], got {len(rect)} value(s)"
            )
        left, top, right, bottom = rect
        if right <= left or bottom <= top:
            raise ValueError(
                "capture.rect must be left < right and top < bottom, "
                f"got {rect}"
            )
        return self


class TemplateVariant(BaseModel):
    """One template image of an image target, with its capture scale."""

    model_config = ConfigDict(extra="allow")

    file: str
    threshold: float | None = None
    scale: float | None = None

    @model_validator(mode="after")
    def _check_threshold(self) -> TemplateVariant:
        """Reject thresholds outside the 0~1 similarity range.

        Raises:
            ValueError: When ``threshold`` is outside ``[0, 1]``.
        """
        if self.threshold is not None and not 0.0 <= self.threshold <= 1.0:
            raise ValueError(
                f"template threshold must be within [0, 1], got {self.threshold}"
            )
        return self


class TemplatePayload(BaseModel):
    """Value of a ``template`` strategy (DESIGN.md §4).

    Attributes:
        templates: Template variants; the first suitable one wins.
        grayscale: Compare in grayscale (faster, tolerant to theme colours).
        region: ``[x1, y1, x2, y2]`` screen ratios to restrict the search.
        multi: Allow multiple hits (``expect: many`` scenarios).
        rescale: Resample the closest template when the display scale
            drifted from the capture scale (last resort, flagged as
            degraded — DESIGN.md §16.10).
        hint: Search around ``capture.rect`` first, and **only** there
            (DESIGN.md §13.6). Off, matching scans the whole screen — needed
            for elements that legitimately move, but it also lets a weak
            template match a look-alike elsewhere.
    """

    model_config = ConfigDict(extra="allow")

    templates: list[TemplateVariant] = Field(min_length=1)
    grayscale: bool = True
    region: list[float] | None = None
    multi: bool = False
    hint: bool = True
    rescale: bool = True

    @model_validator(mode="after")
    def _check_region(self) -> TemplatePayload:
        """Reject malformed search regions.

        Raises:
            ValueError: When ``region`` is not four increasing ratios in [0, 1].
        """
        region = self.region
        if region is None:
            return self
        if len(region) != 4:
            raise ValueError(
                f"region needs [x1, y1, x2, y2], got {len(region)} value(s)"
            )
        x1, y1, x2, y2 = region
        if not all(0.0 <= value <= 1.0 for value in region):
            raise ValueError(f"region ratios must be within [0, 1], got {region}")
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"region must be x1 < x2 and y1 < y2, got {region}")
        return self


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
    timeout: int | None = None

    @model_validator(mode="after")
    def _check_payload(self) -> Strategy:
        """Ensure each engine carries the payload it needs.

        Raises:
            ValueError: When ``image`` lacks ``ref``, ``template`` lacks a valid
                payload, or other engines lack ``value``.
        """
        if self.engine is Engine.IMAGE:
            if not self.ref:
                raise ValueError("image strategy requires 'ref' (target id of the image library)")
        elif self.engine is Engine.TEMPLATE:
            if self.value is None:
                raise ValueError(
                    "template strategy requires 'value' "
                    "(templates / grayscale / region / multi)"
                )
            TemplatePayload.model_validate(self.value)
        elif self.value is None:
            raise ValueError(f"strategy engine '{self.engine.value}' requires 'value'")
        return self

    @property
    def template_payload(self) -> TemplatePayload:
        """Typed view of a ``template`` strategy value.

        Returns:
            The validated payload.

        Raises:
            ValueError: When the strategy is not a ``template`` strategy or its
                value does not match the payload schema.
        """
        if self.engine is not Engine.TEMPLATE:
            raise ValueError(f"strategy engine {self.engine.value!r} is not 'template'")
        return TemplatePayload.model_validate(self.value)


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

    @model_validator(mode="after")
    def _check_image_fallback_is_last(self) -> Target:
        """Reject an ``image`` strategy anywhere but at the end of the chain.

        The image engine is the cross-library *fallback* (DESIGN.md §14.1): it
        only runs after every semantic engine timed out, so a chain where it
        sits before another engine is a modelling mistake — the later engine
        could never win, and the timeout budget would look wrong.

        Raises:
            ValueError: When an ``image`` strategy is not the last one.
        """
        last = len(self.strategies) - 1
        for index, strategy in enumerate(self.strategies):
            if strategy.engine is Engine.IMAGE and index != last:
                raise ValueError(
                    "image strategy must be the last one in the chain "
                    f"(found at #{index} of {len(self.strategies)}); "
                    "it is the cross-library fallback, not a regular engine"
                )
        return self

    @property
    def strategy_summary(self) -> list[str]:
        """Return a compact human-readable view of the strategy chain."""
        return [
            f"{s.engine.value}:{s.ref or s.value}"
            for s in self.strategies
        ]
