"""Path conventions shared by the action layer and the CLI (DESIGN.md §9.1)."""

from __future__ import annotations

from pathlib import Path


def resolve_library_root(base: str | Path | None = None) -> Path:
    """Resolve the ``library/`` directory from a project root (or from itself).

    Args:
        base: Project root, the ``library`` directory, or ``None`` for ``cwd``.

    Returns:
        Candidate library directory; existence is validated by the loader so the
        caller can produce a domain error instead of a bare ``FileNotFoundError``.
    """
    root = Path(base) if base is not None else Path.cwd()
    candidate = root / "library"
    if candidate.is_dir():
        return candidate
    if root.name == "library" and root.is_dir():
        return root
    return candidate
