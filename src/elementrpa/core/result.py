"""Shared action result type for the action layer."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ActionResult:
    """Outcome of one action execution.

    Attributes:
        action: Action name (``click`` / ``input`` / ...).
        target: Human-readable target name.
        engine: Engine that finally matched the element.
        strategy_index: Zero-based index of the matched strategy in the chain.
        matched: Number of elements the winning strategy matched.
        elapsed_ms: Wall-clock duration of the whole action, in milliseconds.
        warnings: Non-fatal notes (e.g. ambiguity when ``expect: one``).
        transport: Which browser channel served the action — ``"cdp"`` or
            ``"extension"`` (DESIGN.md §19.10). Non-browser targets keep the
            default so existing reports stay comparable.
    """

    action: str
    target: str
    engine: str
    strategy_index: int
    matched: int
    elapsed_ms: float
    warnings: list[str] = field(default_factory=list)
    transport: str = "cdp"

    @property
    def ok(self) -> bool:
        """Always true: failures raise instead of returning a result."""
        return True
