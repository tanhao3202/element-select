"""Path conventions shared by the action layer and the CLI (DESIGN.md §9.1, §21).

A frozen build has two different notions of "here", so this module exposes two
roots instead of one:

``bundle_root()``
    Read-only resources shipped **with the program** — ``extension/`` is the
    only one today. In a source checkout this is the repository root. Frozen it
    is ``sys._MEIPASS``, i.e. PyInstaller's ``_internal/`` directory in an
    ``onedir`` build, which is exactly where ``--add-data`` puts things.

``data_root()``
    Writable **user data** — ``library/``, ``reports/``, ``.cache/``. Frozen it
    is the directory holding the executable, **not** ``_internal``: the user has
    to be able to see and back up the library, and keeping it beside the
    executable is what makes the portable package self-contained. An upgrade
    that only replaces program files therefore leaves the library untouched,
    satisfying PROD-03's "升级不丢 ``library/``" criterion without a migration.

In a source checkout both keep their pre-existing values (repository root for
resources, ``cwd`` for data), so nothing about the development flow changes.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

#: Environment override for the data root (tests, multi-profile setups).
HOME_ENV = "ELEMENTRPA_HOME"


def is_frozen() -> bool:
    """True when running inside a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False))


def bundle_root() -> Path:
    """Root of read-only resources bundled with the program.

    Frozen, this is PyInstaller's ``_MEIPASS`` — ``_internal/`` in an ``onedir``
    build, which is where ``--add-data`` drops ``extension/``. It deliberately
    differs from :func:`data_root`: resources belong inside the bundle, user
    data belongs beside the executable.
    """
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def data_root() -> Path:
    """Root of writable user data.

    ``ELEMENTRPA_HOME`` wins over everything, which is what tests use to keep
    runs isolated. Frozen builds default to the executable's directory so the
    portable package stays self-contained; a source checkout keeps ``cwd`` so
    ``elementrpa`` behaves exactly as it did before packaging existed.
    """
    override = os.environ.get(HOME_ENV)
    if override:
        return Path(override).expanduser()
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path.cwd()


def app_dir() -> Path:
    """Per-user directory for tool state that belongs to **no** project.

    Only one thing lives here today: which project the picker opened last
    (``picker-last.json``). It cannot go into the project tree, because the
    whole point is to remember a directory *before* a project is known.

    Resolution: ``ELEMENTRPA_HOME`` (tests) → ``%LOCALAPPDATA%\\elementRPA`` →
    ``~/.elementrpa``. It deliberately does **not** follow :func:`data_root`:
    a portable package that is moved or copied should still remember the user's
    last project.
    """
    override = os.environ.get(HOME_ENV)
    if override:
        return Path(override).expanduser()
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "elementRPA"
    return Path.home() / ".elementrpa"


def resolve_library_root(base: str | Path | None = None) -> Path:
    """Resolve the ``library/`` directory from a project root (or from itself).

    Args:
        base: Project root, the ``library`` directory, or ``None`` meaning "the
            data root" — the executable's directory when frozen, otherwise
            ``cwd`` (see :func:`data_root`).

    Returns:
        Candidate library directory; existence is validated by the loader so the
        caller can produce a domain error instead of a bare ``FileNotFoundError``.
    """
    root = Path(base) if base is not None else data_root()
    candidate = root / "library"
    if candidate.is_dir():
        return candidate
    if root.name == "library" and root.is_dir():
        return root
    return candidate
