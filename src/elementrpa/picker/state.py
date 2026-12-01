"""Persisted picker UI state (window geometry, sash, column widths).

This is disposable UI state, not element data, so it lives in
``<project>/.cache/picker-ui.json`` instead of the library tree. Every field is
validated on load: a corrupt or hand-edited file must never keep the GUI from
starting (ROADMAP UX-05).

The one exception is **which project to open next**: that cannot live inside a
project (it has to be known before any project is chosen), so it goes to
:func:`elementrpa.paths.app_dir` — see :func:`load_last_project`.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from elementrpa.paths import app_dir

STATE_VERSION = 1

# ``WxH`` or ``WxH+X+Y`` — the only shapes ``tk.geometry()`` accepts back.
GEOMETRY_RE = re.compile(r"^\d{2,5}x\d{2,5}([+-]\d{1,5}[+-]\d{1,5})?$")

DEFAULT_COLUMNS: dict[str, int] = {"idx": 36, "engine": 90, "value": 460}
MIN_COLUMN, MAX_COLUMN = 20, 4000
MIN_SASH, MAX_SASH = 60, 8000


@dataclass
class PickerState:
    """One screen's worth of picker state.

    Attributes:
        geometry: Tk geometry string (``"1180x760+120+80"``) or ``None``.
        sash: Horizontal paned-window sash position in pixels.
        columns: Widths of the strategy table columns, keyed by column id.
    """

    geometry: str | None = None
    sash: int | None = None
    columns: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_COLUMNS))

    # ------------------------------------------------------------------ load

    @classmethod
    def load(cls, path: str | Path | None) -> PickerState:
        """Load state from ``path``, falling back to defaults on any problem.

        Args:
            path: JSON file to read; ``None`` or a missing file yields defaults.

        Returns:
            A validated :class:`PickerState` (never raises).
        """
        if path is None:
            return cls()
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # Missing / unreadable / corrupt JSON is normal: start with defaults.
            return cls()
        if not isinstance(raw, dict):
            return cls()
        return cls(
            geometry=cls._clean_geometry(raw.get("geometry")),
            sash=cls._clean_int(raw.get("sash"), MIN_SASH, MAX_SASH),
            columns=cls._clean_columns(raw.get("columns")),
        )

    @staticmethod
    def _clean_geometry(value: Any) -> str | None:
        """Accept only geometry strings Tk can restore."""
        if isinstance(value, str) and GEOMETRY_RE.match(value.strip()):
            return value.strip()
        return None

    @staticmethod
    def _clean_int(value: Any, low: int, high: int) -> int | None:
        """Accept only ints inside ``[low, high]`` (bools are rejected)."""
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return value if low <= value <= high else None

    @classmethod
    def _clean_columns(cls, value: Any) -> dict[str, int]:
        """Keep known columns with sane widths, fill the rest with defaults."""
        columns = dict(DEFAULT_COLUMNS)
        if not isinstance(value, dict):
            return columns
        for key in DEFAULT_COLUMNS:
            width = cls._clean_int(value.get(key), MIN_COLUMN, MAX_COLUMN)
            if width is not None:
                columns[key] = width
        return columns

    # ------------------------------------------------------------------ save

    def as_dict(self) -> dict[str, Any]:
        """Serialise to a JSON-ready dict."""
        return {
            "version": STATE_VERSION,
            "geometry": self.geometry,
            "sash": self.sash,
            "columns": dict(self.columns),
        }

    def save(self, path: str | Path | None) -> bool:
        """Write the state atomically; a write failure must not crash the GUI.

        Args:
            path: Destination JSON file (parent directories are created).

        Returns:
            ``True`` when the file was written, ``False`` on any OS error.
        """
        if path is None:
            return False
        target = Path(path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(target.suffix + ".tmp")
            tmp.write_text(
                json.dumps(self.as_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, target)
        except OSError:
            return False
        return True


# --------------------------------------------------------------- last project

#: File name for "which project did the picker open last", inside
#: :func:`elementrpa.paths.app_dir`.
LAST_PROJECT_FILE = "picker-last.json"


def last_project_path() -> Path:
    """Location of the remembered-project file (does not have to exist)."""
    return app_dir() / LAST_PROJECT_FILE


def load_last_project() -> Path | None:
    """Read the remembered project directory.

    Returns:
        The directory, or ``None`` when nothing was stored, the file is
        unreadable/corrupt, or the directory has since been deleted — the
        picker then simply falls back to the default root instead of starting
        with a directory that cannot be opened.
    """
    try:
        raw = json.loads(last_project_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = raw.get("project") if isinstance(raw, dict) else None
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value)
    return path if path.is_dir() else None


def save_last_project(path: str | Path) -> bool:
    """Persist ``path`` as the project to pre-select next launch.

    Best effort: a read-only profile directory must not stop the GUI from
    working, so every failure is swallowed.

    Returns:
        ``True`` when the file was written.
    """
    target = last_project_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(
            json.dumps(
                {"version": STATE_VERSION, "project": str(Path(path))},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        os.replace(tmp, target)
    except OSError:
        return False
    return True
