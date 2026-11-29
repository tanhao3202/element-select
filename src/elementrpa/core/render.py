"""Parameter rendering for targets (DESIGN.md §5.2).

A target may carry ``params`` declarations and reference them inside strategy
values with ``{{name}}`` placeholders. Rendering substitutes the caller's values
*before* any locator is built, so the engine layer never sees a placeholder.

Example:
    >>> render_target(order_row, {"order_no": "SO-20261129-002"}).strategies[0].value
    "//tr[td[normalize-space()='SO-20261129-002']]//button"
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from elementrpa.core.errors import MissingParam
from elementrpa.core.models import Engine, Strategy, Target

# ``{{name}}`` or ``{{name|fallback text}}`` (fallback may be empty).
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\|([^}]*))?\}\}")

# Same placeholder but wrapped in a matching pair of quotes: ``'{{name}}'``.
QUOTED_PLACEHOLDER = re.compile(
    r"""(['"])\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\|([^}]*))?\}\}\1"""
)


def render_text(text: str, values: Mapping[str, Any]) -> str:
    """Substitute every ``{{name}}`` placeholder found in ``text``.

    Args:
        text: Raw string that may contain placeholders.
        values: Parameter values keyed by name.

    Returns:
        The rendered string; unknown placeholders are left untouched so the
        caller can report all missing names at once.
    """

    def _sub(match: re.Match[str]) -> str:
        name, fallback = match.group(1), match.group(2)
        if name in values and values[name] is not None:
            return str(values[name])
        if fallback is not None:
            return fallback
        return match.group(0)

    return PLACEHOLDER.sub(_sub, text)


def render_value(value: Any, values: Mapping[str, Any]) -> Any:
    """Recursively render placeholders inside str / dict / list payloads."""
    if isinstance(value, str):
        return render_text(value, values)
    if isinstance(value, dict):
        return {key: render_value(item, values) for key, item in value.items()}
    if isinstance(value, list):
        return [render_value(item, values) for item in value]
    return value


def placeholders_in(value: Any) -> set[str]:
    """Collect placeholder names used anywhere inside ``value``."""
    found: set[str] = set()
    if isinstance(value, str):
        found.update(match.group(1) for match in PLACEHOLDER.finditer(value))
    elif isinstance(value, dict):
        for item in value.values():
            found |= placeholders_in(item)
    elif isinstance(value, list):
        for item in value:
            found |= placeholders_in(item)
    return found


def target_placeholders(target: Target) -> set[str]:
    """Return every parameter name referenced by the target's strategy chain."""
    found: set[str] = set()
    for strategy in target.strategies:
        found |= placeholders_in(strategy.value)
    return found


def resolve_values(target: Target, params: Mapping[str, Any] | None) -> dict[str, Any]:
    """Merge caller values with declared defaults.

    Args:
        target: Target carrying optional ``params`` declarations.
        params: Runtime values supplied by the caller.

    Returns:
        Values ready for substitution (defaults fill the gaps).
    """
    values: dict[str, Any] = {}
    for spec in target.params:
        if spec.default is not None:
            values[spec.name] = spec.default
    for name, value in (params or {}).items():
        if value is not None:
            values[name] = value
    return values


def xpath_literal(value: str) -> str:
    """Quote a string as an XPath 1.0 literal (handles quotes inside values).

    XPath 1.0 has no escape character inside string literals, so a value that
    contains both quote kinds must be assembled with ``concat()``.

    Args:
        value: Raw runtime value (e.g. a customer name like ``O'Brien``).

    Returns:
        An XPath expression that evaluates to ``value``.
    """
    if "'" not in value:
        return f"'{value}'"
    if '"' not in value:
        return f'"{value}"'
    parts = value.split("'")
    chunks = [f"'{part}'" for part in parts]
    return "concat(" + ", \"'\", ".join(chunks) + ")"


def _render_xpath(text: str, values: Mapping[str, Any]) -> str:
    """Render an XPath template, escaping values that sit inside a literal.

    A placeholder wrapped in quotes (``td='{{name}}'``) is replaced **together
    with its quotes** by a safe XPath literal, so values containing quotes do
    not break the expression. Unquoted placeholders are substituted verbatim.
    """

    def _quoted(match: re.Match[str]) -> str:
        name, fallback = match.group(2), match.group(3)
        if name in values and values[name] is not None:
            return xpath_literal(str(values[name]))
        if fallback is not None:
            return xpath_literal(fallback)
        return match.group(0)

    def _bare(match: re.Match[str]) -> str:
        name, fallback = match.group(1), match.group(2)
        if name in values and values[name] is not None:
            return str(values[name])
        if fallback is not None:
            return fallback
        return match.group(0)

    text = QUOTED_PLACEHOLDER.sub(_quoted, text)
    return PLACEHOLDER.sub(_bare, text)


def render_strategy_value(strategy: Strategy, values: Mapping[str, Any]) -> Any:
    """Render one strategy payload, applying XPath-aware escaping when needed.

    Args:
        strategy: Strategy of the target being rendered.
        values: Resolved parameter values.

    Returns:
        The rendered payload (dict / list payloads render generically).
    """
    if strategy.engine is Engine.XPATH and isinstance(strategy.value, str):
        return _render_xpath(strategy.value, values)
    return render_value(strategy.value, values)


def render_target(target: Target, params: Mapping[str, Any] | None = None) -> Target:
    """Return a copy of ``target`` with placeholders replaced by ``params``.

    Any number of parameters is supported; each placeholder is substituted
    independently and all missing names are reported at once.

    Args:
        target: The library record (never mutated).
        params: Runtime values, e.g. ``{"customer": "苏州乙公司", "status": "待处理"}``.

    Returns:
        A target whose strategy values contain literal selectors.

    Raises:
        MissingParam: When a required placeholder has no value and no default.
    """
    values = resolve_values(target, params)
    needed = target_placeholders(target)
    if not needed:
        return target

    unresolved = sorted(
        name
        for name in needed
        if name not in values or values[name] is None
    )
    if unresolved:
        declared = [spec.name for spec in target.params]
        raise MissingParam(target.name, unresolved, declared)

    rendered = [
        strategy.model_copy(update={"value": render_strategy_value(strategy, values)})
        for strategy in target.strategies
    ]
    return target.model_copy(update={"strategies": rendered})


def undeclared_params(target: Target) -> list[str]:
    """Return placeholders that are used but missing from ``params`` declarations.

    The picker uses this to auto-declare parameters discovered in edited YAML.
    """
    declared = {spec.name for spec in target.params}
    return sorted(target_placeholders(target) - declared)
