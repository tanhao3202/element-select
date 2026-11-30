"""Flow model, loader and rendering (DESIGN.md §16).

An element says *what* can be clicked; a flow says *in which order*, *with what
data*, and *what to do when it breaks*. Flows live in ``library/flows/`` so a
library export carries them, but they are **not** element targets: the element
index only scans ``tgt_*.yaml`` under the three kind roots, so flows never show
up in ``lib list`` / ``audit`` / the group tree.

Example:
    >>> flows = FlowLibrary("library/flows", library=lib)
    >>> flow = flows.get("登录并下单")
    >>> flow.steps[0].action
    <StepAction.GOTO: 'goto'>
"""

from __future__ import annotations

import io
import re
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from ruamel.yaml import YAML

from elementrpa.core.errors import ElementRPAError, FlowInvalid
from elementrpa.library.library import ElementLibrary

#: Sub-directory of the library that holds flow files.
FLOW_DIR = "flows"

#: Placeholder inside flow fields: dotted paths, unlike element params (§16.3).
FLOW_PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\s*\}\}")

#: Actions that need no ``target``.
TARGETLESS_ACTIONS = frozenset({"goto", "sleep"})


class StepAction(str, Enum):
    """What a step does (one facade method each, plus two control actions)."""

    CLICK = "click"
    INPUT = "input"
    READ = "read"
    COUNT = "count"
    WAIT = "wait"
    ASSERT_THAT = "assert_that"
    SCREENSHOT = "screenshot"
    SCROLL = "scroll"
    GOTO = "goto"
    SLEEP = "sleep"


class RetrySpec(BaseModel):
    """Retry policy: ``1 + times`` attempts with a configurable curve.

    ``none`` waits ``interval_ms`` every time; ``linear`` multiplies it by
    the attempt number; ``exponential`` doubles it (DESIGN.md §16.10).
    """

    model_config = ConfigDict(extra="forbid")

    times: int = Field(default=0, ge=0, le=10)
    interval_ms: int = Field(default=500, ge=0, le=60_000)
    backoff: Literal["none", "linear", "exponential"] = "none"
    max_interval_ms: int = Field(default=30_000, ge=0, le=600_000)

    def delay_ms(self, attempt: int) -> int:
        """Wait before retry number ``attempt`` (1-based), capped.

        Args:
            attempt: Which retry this is (1 = first retry).

        Returns:
            Milliseconds to sleep, never above ``max_interval_ms``.
        """
        if self.backoff == "linear":
            raw = self.interval_ms * attempt
        elif self.backoff == "exponential":
            raw = self.interval_ms * 2 ** max(0, attempt - 1)
        else:
            raw = self.interval_ms
        return min(raw, self.max_interval_ms)


class FlowDefaults(BaseModel):
    """Flow-wide defaults; every step may override them."""

    model_config = ConfigDict(extra="forbid")

    timeout_ms: int = Field(default=10_000, ge=1)
    retry: RetrySpec = Field(default_factory=RetrySpec)


class FlowStep(BaseModel):
    """One step of a flow (DESIGN.md §16.2).

    Attributes:
        id: Step identifier, filled with ``step_<n>`` when omitted.
        action: What to do.
        target: Library reference (path / id / alias); unused by goto / sleep.
        text: Input text (``input``) — rendered before use.
        url: Destination (``goto``) — rendered before use.
        condition: ``assert_that`` condition.
        value: Expected value for count-style conditions.
        state: ``wait`` state, defaults to ``appear``.
        amount: ``scroll`` distance in pixels.
        ms: ``sleep`` duration.
        params: Element parameters merged with flow ``vars`` when rendering.
        save_as: Context key for the result; defaults to :attr:`id`.
        timeout_ms: Step-level timeout override.
        retry: Step-level retry override.
    """

    model_config = ConfigDict(extra="forbid")

    id: str | None = None
    action: StepAction
    target: str | None = None
    text: str | None = None
    url: str | None = None
    condition: str | None = None
    value: Any | None = None
    state: str | None = None
    amount: int | None = None
    ms: int | None = Field(default=None, ge=0, le=600_000)
    params: dict[str, Any] = Field(default_factory=dict)
    save_as: str | None = None
    timeout_ms: int | None = Field(default=None, ge=1)
    retry: RetrySpec | None = None

    @model_validator(mode="after")
    def _check_requirements(self) -> FlowStep:
        """Reject steps whose action is missing its required field.

        Raises:
            ValueError: ``target`` / ``text`` / ``url`` / ``condition`` missing.
        """
        if self.action.value not in TARGETLESS_ACTIONS and not self.target:
            raise ValueError(f"action {self.action.value!r} 需要 target")
        if self.action is StepAction.INPUT and not self.text:
            raise ValueError("action 'input' 需要 text")
        if self.action is StepAction.GOTO and not self.url:
            raise ValueError("action 'goto' 需要 url")
        if self.action is StepAction.ASSERT_THAT and not self.condition:
            raise ValueError("action 'assert_that' 需要 condition")
        return self

    @property
    def key(self) -> str:
        """Context key used by ``{{steps.<key>...}}`` references."""
        return self.save_as or self.id or ""


class Flow(BaseModel):
    """A runnable sequence of steps (DESIGN.md §16.2)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    description: str = ""
    vars: dict[str, Any] = Field(default_factory=dict)
    defaults: FlowDefaults = Field(default_factory=FlowDefaults)
    steps: list[FlowStep] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def _check_steps(self) -> Flow:
        """Fill missing ids, then reject duplicates and forward references.

        Raises:
            ValueError: Repeated step id / context key, or a ``{{steps.x}}``
                reference to a step that has not run yet.
        """
        ids: set[str] = set()
        keys: list[str] = []
        for index, step in enumerate(self.steps, start=1):
            if not step.id:
                step.id = f"step_{index}"
            if step.id in ids:
                raise ValueError(f"步骤 id 重复：{step.id!r}")
            ids.add(step.id)
            key = step.key
            if key in keys:
                raise ValueError(f"步骤引用名重复：{key!r}（save_as 或 id）")
            for name in step_placeholders(step):
                if not name.startswith("steps."):
                    continue
                referenced = name.split(".")[1]
                if referenced not in keys:
                    raise ValueError(
                        f"步骤 {step.id} 引用了尚未出现的 {{{{steps.{referenced}}}}}"
                        "（只能引用前面步骤的产出）"
                    )
            keys.append(key)
        return self

    def keys(self) -> list[str]:
        """Context keys in execution order."""
        return [step.key for step in self.steps]


def step_placeholders(step: FlowStep) -> set[str]:
    """Every placeholder name used by a step's editable fields."""
    found: set[str] = set()
    for value in (step.text, step.url, step.value, step.params):
        found |= placeholders_of(value)
    return found


def flow_var_names(flow: Flow) -> set[str]:
    """Variables the flow reads as ``{{vars.x}}`` (data-driven column needs)."""
    found: set[str] = set()
    for step in flow.steps:
        for name in step_placeholders(step):
            parts = name.split(".")
            if parts[0] == "vars" and len(parts) >= 2:
                found.add(parts[1])
    return found


def placeholders_of(value: Any) -> set[str]:
    """Collect dotted placeholder names inside str / dict / list payloads."""
    found: set[str] = set()
    if isinstance(value, str):
        found.update(match.group(1) for match in FLOW_PLACEHOLDER.finditer(value))
    elif isinstance(value, dict):
        for item in value.values():
            found |= placeholders_of(item)
    elif isinstance(value, list):
        for item in value:
            found |= placeholders_of(item)
    return found


def lookup(context: dict[str, Any], dotted: str) -> Any:
    """Resolve a dotted path inside the run context.

    Args:
        context: ``{"vars": {...}, "steps": {...}}``.
        dotted: e.g. ``vars.user`` or ``steps.order.text``.

    Returns:
        The resolved value.

    Raises:
        FlowInvalid: The path does not exist (message lists what is available).
    """
    if dotted.startswith("creds."):
        # Secrets live outside the flow file (DESIGN.md §17.2); the store is
        # injected into the run context so this module stays dependency-free.
        store = context.get("creds")
        require = getattr(store, "require", None)
        name = dotted.split(".", 1)[1]
        if require is None:
            raise FlowInvalid(
                f"引用不存在：{{{{{dotted}}}}}（本次运行没有配置凭据库）"
            )
        return require(name)

    node: Any = context
    walked: list[str] = []
    for part in dotted.split("."):
        walked.append(part)
        if not isinstance(node, dict) or part not in node:
            where = ".".join(walked[:-1]) or "context"
            available = ", ".join(sorted(node)) if isinstance(node, dict) else "—"
            raise FlowInvalid(
                f"引用不存在：{{{{{dotted}}}}}（{where} 里只有：{available}）\n"
                "  → 检查步骤 id / save_as 与 vars 定义"
            )
        node = node[part]
    return node


def render_flow_value(value: Any, context: dict[str, Any]) -> Any:
    """Render ``{{...}}`` placeholders inside a step value.

    A string that is *exactly* one placeholder keeps the resolved value's type,
    so ``"{{steps.rows.matched}}"`` stays an ``int`` and ``count`` comparisons
    do not depend on string coercion.

    Unresolvable placeholders raise instead of being left in the string: sending
    a literal ``{{user}}`` into an input box is worse than failing the step.
    """
    if isinstance(value, str):
        whole = FLOW_PLACEHOLDER.fullmatch(value.strip())
        if whole is not None:
            return lookup(context, whole.group(1))

        def _sub(match: re.Match[str]) -> str:
            resolved = lookup(context, match.group(1))
            return "" if resolved is None else str(resolved)

        return FLOW_PLACEHOLDER.sub(_sub, value)
    if isinstance(value, dict):
        return {key: render_flow_value(item, context) for key, item in value.items()}
    if isinstance(value, list):
        return [render_flow_value(item, context) for item in value]
    return value


class FlowLibrary:
    """Load and validate the flows stored in ``library/flows``.

    Args:
        root: Directory holding ``*.yaml`` flows.
        library: Element library used to resolve ``step.target`` references.
            Without it, targets are only checked for presence.
    """

    def __init__(
        self, root: Path | str, *, library: ElementLibrary | None = None
    ) -> None:
        self.root = Path(root)
        self.library = library
        self._yaml = YAML()
        self._yaml.indent(mapping=2, sequence=4, offset=2)
        self._yaml.width = 120
        self._yaml.allow_unicode = True

    # ------------------------------------------------------------- discovery

    def names(self) -> list[str]:
        """Flow names (file stems) sorted for stable output."""
        if not self.root.is_dir():
            return []
        return sorted(path.stem for path in self.root.glob("*.yaml"))

    def path_of(self, name: str) -> Path:
        """Absolute path of a flow file."""
        return self.root / f"{name}.yaml"

    def exists(self, name: str) -> bool:
        """Whether a flow file exists."""
        return self.path_of(name).is_file()

    # ------------------------------------------------------------- load/save

    def get(self, name: str) -> Flow:
        """Load, validate and resolve one flow.

        Args:
            name: Flow name (file stem).

        Returns:
            The validated flow with step ids filled in.

        Raises:
            FlowInvalid: File missing, YAML broken, schema invalid, or a
                ``target`` reference cannot be resolved.
        """
        path = self.path_of(name)
        if not path.is_file():
            known = ", ".join(self.names()) or "（空）"
            raise FlowInvalid(f"流程不存在：{name!r}\\n  已有流程：{known}")
        try:
            raw = self._read_yaml(path)
        except Exception as exc:
            raise FlowInvalid(f"流程 YAML 解析失败：{path}\\n  {exc}") from exc
        try:
            flow = Flow.model_validate(raw)
        except Exception as exc:
            raise FlowInvalid(f"流程 {name!r} 校验失败：{exc}") from exc
        self._check_targets(flow)
        return flow

    def save(self, flow: Flow) -> Path:
        """Write ``flow`` as ``<name>.yaml`` (same emitter as element records)."""
        path = self.path_of(flow.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = flow.model_dump(mode="json", exclude_none=True)
        stream = io.StringIO()
        self._yaml.dump(data, stream)
        path.write_text(stream.getvalue(), encoding="utf-8")
        return path

    # ----------------------------------------------------------------- audit

    def audit(self) -> list[str]:
        """Every load problem across the flow directory (empty when healthy)."""
        problems: list[str] = []
        for name in self.names():
            try:
                self.get(name)
            except FlowInvalid as exc:
                problems.append(f"{name}: {exc}")
        return problems

    # -------------------------------------------------------------- internals

    def _read_yaml(self, path: Path) -> Any:
        """Parse one YAML file with the project's loader settings."""
        return self._yaml.load(path.read_text(encoding="utf-8")) or {}

    def _check_targets(self, flow: Flow) -> None:
        """Verify every ``step.target`` resolves in the element library."""
        if self.library is None:
            return
        for step in flow.steps:
            if not step.target:
                continue
            try:
                self.library.get(step.target)
            except ElementRPAError as exc:
                raise FlowInvalid(
                    f"流程 {flow.name!r} 的步骤 {step.id} 引用了不存在的元素："
                    f"{step.target!r}\\n  {exc}"
                ) from exc
