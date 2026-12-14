"""Element library: YAML-backed target storage (docs/DESIGN.md §9).

Layout (fixed position: ``<project>/library``)::

    library/
    ├── browser/<ascii-group...>/tgt_*.yaml
    ├── desktop/<ascii-group...>/tgt_*.yaml
    └── image/<ascii-group...>/tgt_*.yaml

Storage paths are **ASCII only** (directory names match ``[A-Za-z0-9._-]+``);
Chinese stays in record fields such as ``name`` (and optional ``_group.yaml``
``title``). Element files are always ``tgt_NNNNNN.yaml``.

Reference forms (DESIGN.md §9.2)::

    "browser/purchase/login/username"     # kind/group path/name
    "tgt_000001"                          # id
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import zipfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from elementrpa.core.errors import DuplicateName, LibraryError, TargetNotFound
from elementrpa.core.models import Engine, Target

KINDS = ("browser", "desktop", "image")
TARGET_GLOB = "tgt_*.yaml"

#: Directories a fresh library starts with (``flows`` holds process YAML, so it
#: is not a ``KINDS`` entry but still belongs to the skeleton).
SKELETON_DIRS = (*KINDS, "flows")


def create_skeleton(root: str | Path) -> list[str]:
    """Create the empty library layout under ``root`` (idempotent).

    Args:
        root: Library root (``<project>/library``); parents are created too.

    Returns:
        Names of the directories that did **not** exist yet, in
        :data:`SKELETON_DIRS` order — an empty list means "already there".
    """
    base = Path(root)
    created: list[str] = []
    for name in SKELETON_DIRS:
        target = base / name
        if not target.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            created.append(name)
    return created

#: Directory segments must be ASCII and shell/git friendly.
GROUP_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

#: Export archive format markers (DESIGN.md §9.5).
EXPORT_FORMAT = "elementrpa-library"
EXPORT_FORMAT_VERSION = 1
CONFLICT_MODES = ("merge", "skip", "overwrite")


@dataclass
class ImportResult:
    """Summary of one :meth:`ElementLibrary.import_` call."""

    archive: Path
    root: str
    imported: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    id_map: dict[str, str] = field(default_factory=dict)

    @property
    def remapped(self) -> int:
        """Number of ids that had to be reassigned (merge / collision)."""
        return sum(1 for old, new in self.id_map.items() if old != new)

    def __len__(self) -> int:
        return len(self.imported)


@dataclass
class _PlannedTarget:
    """One target scheduled for import (before anything is written)."""

    raw: Any
    old_id: str
    new_id: str
    name: str
    dest_group: str


class ElementLibrary:
    """Loads and indexes the YAML element library located at ``root``.

    v0 behaviour: full scan on init (files are small), in-memory index, per-access
    mtime check for hot reload. The compiled ``.cache/library.bin`` layer
    (DESIGN.md §9.3) is a later optimisation and not required by the API.

    Args:
        root: Library root directory (``<project>/library``).

    Raises:
        LibraryError: When the root does not exist or a target file is invalid.
    """

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise LibraryError(
                f"library root does not exist: {self.root}\n"
                "  → run `elementrpa setup` to create it "
                "(便携版：先跑一次 elementrpa.exe setup)"
            )

        self._yaml = YAML()
        self._yaml.preserve_quotes = True
        self._yaml.indent(mapping=2, sequence=4, offset=2)
        self._yaml.width = 120
        self._yaml.allow_unicode = True

        # "kind/group/name" -> Target  |  id -> Target  |  id -> file Path
        self._by_ref: dict[str, Target] = {}
        self._by_id: dict[str, Target] = {}
        self._files: dict[str, Path] = {}
        self._ref_of_file: dict[str, str] = {}
        self._mtimes: dict[str, float] = {}
        self._groups: set[str] = set()

        self._scan()

    # ------------------------------------------------------------------ scanning

    def _scan(self) -> None:
        """(Re)build the whole in-memory index from disk."""
        self._by_ref.clear()
        self._by_id.clear()
        self._files.clear()
        self._ref_of_file.clear()
        self._mtimes.clear()
        self._groups.clear()

        for kind in KINDS:
            if (self.root / kind).is_dir():
                self._groups.add(kind)

        for path in self._yaml_files():
            self._load_file(path)

    def _yaml_files(self) -> Iterator[Path]:
        """Yield every target YAML file under the three kind roots, sorted."""
        for kind in KINDS:
            kind_dir = self.root / kind
            if kind_dir.is_dir():
                yield from sorted(kind_dir.rglob(TARGET_GLOB))

    def _load_file(self, path: Path) -> Target:
        """Parse one YAML file, validate it and (re)index the target.

        Args:
            path: Absolute path of a ``tgt_*.yaml`` file.

        Returns:
            The validated target.

        Raises:
            LibraryError: On YAML/schema errors.
            DuplicateName: When another file in the same group uses the same name.
        """
        try:
            raw: Any = self._yaml.load(path.read_text(encoding="utf-8")) or {}
        except Exception as exc:
            raise LibraryError(f"cannot parse YAML {path}: {exc}") from exc

        try:
            target = Target.model_validate(raw)
        except Exception as exc:
            raise LibraryError(f"invalid target file {path}: {exc}") from exc

        group_key = self._group_key(path)
        self._check_group_segments(group_key, path)
        ref = f"{group_key}/{target.name}"

        segments = group_key.split("/")
        for index in range(1, len(segments) + 1):
            self._groups.add("/".join(segments[:index]))

        previous_file = self._files.get(target.id)
        if previous_file is not None and previous_file != path:
            raise LibraryError(
                f"duplicate target id {target.id!r}: {previous_file} and {path}"
            )

        existing = self._by_ref.get(ref)
        if existing is not None and existing.id != target.id:
            raise DuplicateName(ref, str(self._files.get(existing.id)), str(path))

        self._drop_file_index(path)
        self._by_ref[ref] = target
        self._by_id[target.id] = target
        self._files[target.id] = path
        self._ref_of_file[str(path)] = ref
        self._mtimes[str(path)] = path.stat().st_mtime
        return target

    def _drop_file_index(self, path: Path) -> None:
        """Remove stale index entries that point at ``path``."""
        old_ref = self._ref_of_file.pop(str(path), None)
        if old_ref is not None and old_ref in self._by_ref:
            del self._by_ref[old_ref]

    def _group_key(self, path: Path) -> str:
        """Return the ``kind/group/...`` key of a target file (without name)."""
        rel = path.resolve().relative_to(self.root)
        return "/".join(rel.parts[:-1])

    @staticmethod
    def check_group_path(group: str) -> list[str]:
        """Validate a ``kind/group/...`` path and return its segments.

        Args:
            group: Group path such as ``"browser/purchase/login"``.

        Returns:
            The normalised segment list.

        Raises:
            LibraryError: When the kind is unknown or a segment is not ASCII.
        """
        parts = [part for part in group.strip().strip("/").split("/") if part]
        if not parts or parts[0] not in KINDS:
            raise LibraryError(
                f"group path must start with one of {KINDS}: {group!r}"
            )
        for part in parts[1:]:
            if not GROUP_SEGMENT_RE.match(part):
                raise LibraryError(
                    f"group directory must be ASCII ([A-Za-z0-9._-]): {part!r} in {group!r}\n"
                    "  use an ASCII folder name (e.g. 'login') — Chinese belongs in "
                    "target names or _group.yaml title"
                )
        return parts

    def _check_group_segments(self, group_key: str, path: Path) -> None:
        """Raise when an on-disk group directory violates the ASCII rule.

        Args:
            group_key: ``kind/group/...`` key derived from the file path.
            path: File being loaded (used in the error message).

        Raises:
            LibraryError: On a non-ASCII group segment.
        """
        segments = group_key.split("/")
        for part in segments[1:]:
            if not GROUP_SEGMENT_RE.match(part):
                raise LibraryError(
                    f"非 ASCII 分组目录: {path}\n"
                    f"  违规片段: {part!r}\n"
                    "  存储路径必须为 ASCII（字母/数字/._-），中文请放元素 name 或 "
                    "_group.yaml 的 title"
                )

    # ------------------------------------------------------------------- lookup

    def get(self, ref: str | Target) -> Target:
        """Resolve a reference string or pass a target through.

        Args:
            ref: ``"kind/group/name"`` path, a target id, or a ``Target``.

        Returns:
            The resolved target (mtime-checked; stale files are reloaded).

        Raises:
            TargetNotFound: When the reference cannot be resolved.
            LibraryError: When the reloaded file becomes invalid.
        """
        if isinstance(ref, Target):
            return ref

        key = str(ref).strip().strip("/")
        target = self._by_ref.get(key) or self._by_id.get(key)
        if target is None:
            raise TargetNotFound(key)

        return self._reload_if_stale(target)

    # ------------------------------------------------------------ group tree

    def group_prefixes(self) -> set[str]:
        """Return every known group path (``browser``, ``browser/poc``, ...)."""
        return set(self._groups)

    def child_groups(self, prefix: str = "") -> list[str]:
        """Return the direct child group names under ``prefix``."""
        base = prefix.strip("/")
        names: list[str] = []
        for group in self._groups:
            if not base:
                if "/" not in group:
                    names.append(group)
            elif group.startswith(base + "/") and "/" not in group[len(base) + 1 :]:
                names.append(group[len(base) + 1 :])
        return sorted(names)

    def child_targets(self, prefix: str = "") -> list[Target]:
        """Return the targets stored directly under ``prefix``."""
        base = prefix.strip("/")
        if not base:
            return []
        found = [
            target
            for ref, target in self._by_ref.items()
            if ref.rsplit("/", 1)[0] == base
        ]
        return sorted(found, key=lambda item: item.name)

    def leaves_under(self, prefix: str) -> list[Target]:
        """Return every target in the subtree rooted at ``prefix``."""
        base = prefix.strip("/")
        if not base:
            return self.all_targets()
        return [
            target
            for ref, target in sorted(self._by_ref.items())
            if ref.startswith(base + "/")
        ]

    def group_title(self, prefix: str) -> str | None:
        """Return the human-readable title declared in ``<prefix>/_group.yaml``.

        Directory names are ASCII by rule, so the Chinese label lives in the
        optional ``title`` field next to the group (DESIGN.md §9.1).

        Args:
            prefix: Group path such as ``"browser/poc/login"``.

        Returns:
            The title, or ``None`` when the file is absent / has no title.
        """
        parts = [part for part in prefix.strip("/").split("/") if part]
        if not parts:
            return None
        path = self.root.joinpath(*parts) / "_group.yaml"
        if not path.is_file():
            return None
        try:
            data = self._yaml.load(path.read_text(encoding="utf-8")) or {}
        except Exception:  # noqa: BLE001 - a broken title must not break the tree
            return None
        title = data.get("title") if isinstance(data, Mapping) else None
        return str(title).strip() or None if title is not None else None

    def rename_group(self, old: str, new: str) -> Path:
        """Rename (move) a group directory, keeping its targets and assets.

        References are derived from the directory path, and cross-element
        references use ids, so nothing else needs rewriting.

        Args:
            old: Existing group path (``browser/poc/login``).
            new: New group path, same kind, must not exist.

        Returns:
            The new directory path.

        Raises:
            LibraryError: On invalid paths, kind mismatch, existing target,
                or when moving a group into itself.
        """
        old_parts = self.check_group_path(old)
        new_parts = self.check_group_path(new)
        if len(old_parts) < 2 or len(new_parts) < 2:
            raise LibraryError(
                "cannot rename a kind root; pass a group path such as browser/poc/login"
            )
        if old_parts[0] != new_parts[0]:
            raise LibraryError(
                f"kind mismatch: {old!r} is {old_parts[0]}, {new!r} is {new_parts[0]}"
            )

        old_dir = self.root.joinpath(*old_parts)
        new_dir = self.root.joinpath(*new_parts)
        if not old_dir.is_dir():
            raise LibraryError(f"group does not exist: {old!r}")
        if new_dir.exists():
            raise LibraryError(f"destination already exists: {new!r}")
        if new_dir.is_relative_to(old_dir):
            raise LibraryError(f"cannot move {old!r} into itself ({new!r})")

        try:
            new_dir.parent.mkdir(parents=True, exist_ok=True)
            old_dir.rename(new_dir)
        except OSError as exc:
            raise LibraryError(f"cannot rename {old_dir} -> {new_dir}: {exc}") from exc
        self.refresh()
        return new_dir

    @property
    def browser(self) -> GroupView:
        """Object view over the browser library."""
        return GroupView(self, ("browser",))

    @property
    def desktop(self) -> GroupView:
        """Object view over the desktop library."""
        return GroupView(self, ("desktop",))

    @property
    def image(self) -> GroupView:
        """Object view over the image library."""
        return GroupView(self, ("image",))

    @property
    def root_view(self) -> GroupView:
        """Object view over the whole library (``lib.root_view.browser...``)."""
        return GroupView(self)

    def _reload_if_stale(self, target: Target) -> Target:
        """Reload the backing file when its mtime changed (hot reload).

        Returns:
            The (possibly reloaded) target instance.

        Raises:
            TargetNotFound: When the backing file was deleted.
        """
        path = self._files.get(target.id)
        if path is None:
            return target
        try:
            mtime = path.stat().st_mtime
        except FileNotFoundError:
            self._by_id.pop(target.id, None)
            self._drop_file_index(path)
            self._files.pop(target.id, None)
            raise TargetNotFound(f"{target.id} (file removed: {path})") from None
        if mtime != self._mtimes.get(str(path)):
            return self._load_file(path)
        return target

    def all_targets(self) -> list[Target]:
        """Return every indexed target (sorted by reference key)."""
        return [self._by_ref[key] for key in sorted(self._by_ref)]

    def names(self) -> list[str]:
        """Return every reference key (for CLI listing / GUI tree)."""
        return sorted(self._by_ref)

    def path_of(self, ref: str | Target) -> Path:
        """Return the YAML file backing a target."""
        target = self.get(ref)
        path = self._files.get(target.id)
        if path is None:
            raise TargetNotFound(str(ref))
        return path

    def ref_of(self, ref: str | Target) -> str:
        """Return the ``kind/group/name`` reference of a target.

        Args:
            ref: Target reference (path string / id / Target).

        Returns:
            The canonical reference string.

        Raises:
            TargetNotFound: When the target does not exist.
        """
        target = self.get(ref)
        path = self._files.get(target.id)
        if path is None:
            raise TargetNotFound(str(ref))
        return self._ref_of_file.get(str(path), f"{self._group_key(path)}/{target.name}")

    # -------------------------------------------------------------------- write

    def refresh(self) -> None:
        """Rebuild the whole in-memory index from disk."""
        self._scan()

    def _next_target_id(self) -> str:
        """Allocate the next ``tgt_NNNNNN`` id based on existing targets."""
        max_number = 0
        for target_id in self._by_id:
            match = re.fullmatch(r"tgt_(\d+)", target_id)
            if match:
                max_number = max(max_number, int(match.group(1)))
        return f"tgt_{max_number + 1:06d}"

    def create_target(
        self,
        group: str,
        target: Target,
        *,
        screenshot: bytes | None = None,
    ) -> Target:
        """Create a new target file under ``group`` (``kind/group[/subgroup]``).

        Args:
            group: Group path, e.g. ``"browser/purchase/login"``.
            target: Target payload; an empty ``id`` triggers auto-allocation.
            screenshot: Optional PNG bytes of the element. When given, the file
                is stored as ``shots/<id>.png`` and referenced from
                ``capture.screenshot`` (DESIGN.md §9.3).

        Returns:
            The created target (now indexed).

        Raises:
            LibraryError: When the group path is invalid / kind mismatched / id taken.
            DuplicateName: When a target with the same name already exists in the group.
        """
        parts = self.check_group_path(group)
        if len(parts) < 2:
            raise LibraryError(
                f"invalid group path {group!r}: expected <browser|desktop|image>/<group>"
            )
        if target.kind.value != parts[0]:
            raise LibraryError(
                f"kind mismatch: target is {target.kind.value!r}, group is {parts[0]!r}"
            )

        new_id = target.id.strip() or self._next_target_id()
        if new_id in self._by_id:
            raise LibraryError(f"target id already exists: {new_id!r}")

        key = f"{'/'.join(parts)}/{target.name}"
        if key in self._by_ref:
            raise DuplicateName(
                key, str(self._files.get(self._by_ref[key].id)), "(new target)"
            )

        folder = self.root.joinpath(*parts)
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise LibraryError(f"cannot create group folder {folder}: {exc}") from exc

        data = target.model_dump(mode="json", exclude_none=True)
        data["id"] = new_id
        if screenshot:
            shot_name = f"shots/{new_id}.png"
            shot_path = folder / shot_name
            try:
                shot_path.parent.mkdir(parents=True, exist_ok=True)
                shot_path.write_bytes(screenshot)
            except OSError as exc:
                raise LibraryError(f"cannot write screenshot {shot_path}: {exc}") from exc
            capture = data.get("capture") or {}
            capture["screenshot"] = shot_name
            data["capture"] = capture
        path = folder / f"{new_id}.yaml"
        self._write_yaml(data, path)
        return self._load_file(path)

    def delete(self, ref: str | Target) -> Path:
        """Delete a target's YAML file and drop it from the index.

        Args:
            ref: Target reference (path string / id / Target).

        Returns:
            The removed file path.

        Raises:
            TargetNotFound: When the target does not exist.
            LibraryError: When the file cannot be removed.
        """
        target = self.get(ref)
        path = self._files.get(target.id)
        if path is None:
            raise TargetNotFound(str(ref))
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise LibraryError(f"cannot delete {path}: {exc}") from exc
        self._by_id.pop(target.id, None)
        self._files.pop(target.id, None)
        self._drop_file_index(path)
        self._mtimes.pop(str(path), None)
        return path

    def attach_screenshot(self, ref: str | Target, png: bytes) -> Target:
        """Store a screenshot for an existing target and reference it in YAML.

        Args:
            ref: Target reference (path string / id / Target).
            png: PNG bytes captured from the live element.

        Returns:
            The reloaded target with ``capture.screenshot`` pointing at the file.

        Raises:
            LibraryError: When the image cannot be written.
        """
        target = self.get(ref)
        path = self.path_of(target)
        shot_name = f"shots/{target.id}.png"
        shot_path = path.parent / shot_name
        try:
            shot_path.parent.mkdir(parents=True, exist_ok=True)
            shot_path.write_bytes(png)
        except OSError as exc:
            raise LibraryError(f"cannot write screenshot {shot_path}: {exc}") from exc

        data = self._yaml.load(path.read_text(encoding="utf-8"))
        capture = data.get("capture")
        if not isinstance(capture, Mapping):
            capture = {}
            data["capture"] = capture
        capture["screenshot"] = shot_name
        self._write_yaml(data, path)
        return self._load_file(path)

    def validate_text(self, text: str) -> Target:
        """Validate raw YAML text as a target document.

        Args:
            text: Full YAML document.

        Returns:
            The validated target.

        Raises:
            LibraryError: When YAML or schema validation fails.
        """
        try:
            raw: Any = self._yaml.load(text) or {}
            return Target.model_validate(raw)
        except Exception as exc:
            raise LibraryError(f"invalid YAML: {exc}") from exc

    def write_text(self, ref: str | Target, text: str) -> Target:
        """Validate and overwrite a target file with raw YAML text.

        Args:
            ref: Target reference; the file is the one currently backing it.
            text: Full YAML document to write.

        Returns:
            The reloaded target.

        Raises:
            LibraryError: When validation or writing fails.
        """
        self.validate_text(text)
        path = self.path_of(ref)
        try:
            path.write_text(text, encoding="utf-8", newline="\n")
        except OSError as exc:
            raise LibraryError(f"cannot write {path}: {exc}") from exc
        return self._load_file(path)

    def update_target(
        self,
        ref: str | Target,
        *,
        name: str | None = None,
        expect: str | None = None,
        tags: list[str] | None = None,
        aliases: list[str] | None = None,
        params: list[dict[str, Any]] | None = None,
        strategies: list[dict[str, Any]] | None = None,
    ) -> Target:
        """Update editable fields in place, preserving YAML comments.

        Structural edits (strategy list) rewrite only the ``strategies`` node;
        comments elsewhere in the document survive the round-trip.

        Args:
            ref: Target reference (path string / id / Target).
            name: New name (``None`` keeps the current one).
            expect: New expect value (``"one"`` / ``"many"``).
            tags: Replacement tag list.
            aliases: Replacement alias list.
            params: Replacement parameter declarations (DESIGN.md §5.2).
            strategies: Replacement strategy list as plain dicts.

        Returns:
            The reloaded target.

        Raises:
            LibraryError: When the resulting document fails validation.
        """
        target = self.get(ref)
        path = self.path_of(target)
        data = self._yaml.load(path.read_text(encoding="utf-8"))

        if name is not None:
            data["name"] = name
        if expect is not None:
            data["expect"] = expect
        if tags is not None:
            data["tags"] = list(tags)
        if aliases is not None:
            data["aliases"] = list(aliases)
        if params is not None:
            if params:
                data["params"] = [dict(item) for item in params]
            else:
                data.pop("params", None)
        if strategies is not None:
            # 尽量原地重写序列，让挂在 "strategies" 节点上的注释活过 round-trip；
            # 条目本身按 engine 复用旧 CommentedMap，条目内/行尾注释也不丢。
            # 找不到同名 engine 的新条目才新建（注释无从对应）。
            existing = data.get("strategies")
            if isinstance(existing, CommentedSeq):
                old_nodes = list(existing)
                used: set[int] = set()
                rebuilt: list[Any] = []
                for item in strategies:
                    match: int | None = None
                    for pos, node in enumerate(old_nodes):
                        if pos in used or not isinstance(node, CommentedMap):
                            continue
                        if node.get("engine") == item.get("engine"):
                            match = pos
                            break
                    if match is None:
                        rebuilt.append(dict(item))
                        continue
                    used.add(match)
                    node = old_nodes[match]
                    for key in [key for key in node if key not in item]:
                        del node[key]
                    for key, value in item.items():
                        node[key] = value
                    rebuilt.append(node)
                existing[:] = rebuilt
            else:
                data["strategies"] = [dict(item) for item in strategies]

        # Validate a plain copy BEFORE dumping: ruamel consumes comment markers
        # on the first dump, so the document must be serialised only once.
        try:
            Target.model_validate(_plain(data))
        except Exception as exc:
            raise LibraryError(f"invalid target update: {exc}") from exc

        self._write_yaml(data, path)
        return self._load_file(path)

    def _dump_text(self, data: Any) -> str:
        """Serialise a YAML document object back to text (does NOT consume comments).

        Kept as a utility for callers that only need the rendered text.
        """
        stream = io.StringIO()
        self._yaml.dump(data, stream)
        return stream.getvalue()

    def rename(self, ref: str | Target, new_name: str) -> Target:
        """Rename a target in place, preserving YAML comments (round-trip).

        Args:
            ref: Target reference (path string / id / Target).
            new_name: New unique name inside the same group.

        Returns:
            The reloaded target with the new name.

        Raises:
            DuplicateName: When the new name already exists in the group.
            LibraryError: When rewriting the file fails.
        """
        target = self.get(ref)
        path = self.path_of(target)

        key = f"{self._group_key(path)}/{new_name}"
        existing = self._by_ref.get(key)
        if existing is not None and existing.id != target.id:
            raise DuplicateName(key, str(path), str(self._files.get(existing.id)))

        data = self._yaml.load(path.read_text(encoding="utf-8"))
        data["name"] = new_name
        self._write_yaml(data, path)
        return self._load_file(path)

    def _write_yaml(self, data: Any, path: Path) -> None:
        """Atomically rewrite a YAML document (temp file + replace)."""
        tmp = path.with_name(path.name + ".tmp")
        try:
            with tmp.open("w", encoding="utf-8", newline="\n") as fh:
                self._yaml.dump(data, fh)
            tmp.replace(path)
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            raise LibraryError(f"cannot write {path}: {exc}") from exc

    # ------------------------------------------------------------ export/import

    def export(self, group: str | None, destination: str | Path) -> Path:
        """Package a group (or the whole library) into a portable zip.

        The archive is self-contained: ``manifest.yaml`` (format version,
        per-file SHA256, element count) plus ``payload/`` holding the original
        directory tree, screenshots and template images (DESIGN.md §9.5).

        Args:
            group: Group path to export, or ``None``/``""`` for the whole library.
            destination: Target zip path (``.zip`` is appended when missing).

        Returns:
            The written archive path.

        Raises:
            LibraryError: When the group is missing, empty, or the zip cannot
                be written.
        """
        root_key = ""
        if group:
            parts = self.check_group_path(group)
            root_key = "/".join(parts)
            base = self.root.joinpath(*parts)
            if not base.is_dir():
                raise LibraryError(f"group does not exist: {group!r}")
        else:
            base = self.root

        files = [
            path
            for path in sorted(base.rglob("*"))
            if path.is_file() and self._is_exportable(path)
        ]
        if not files:
            raise LibraryError(f"nothing to export under {root_key or 'library root'}")

        dest = Path(destination)
        if dest.suffix.lower() != ".zip":
            dest = dest.with_name(dest.name + ".zip")
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise LibraryError(f"cannot create {dest.parent}: {exc}") from exc

        entries = [
            {
                "path": f"payload/{path.relative_to(self.root).as_posix()}",
                "sha256": _sha256_file(path),
                "size": path.stat().st_size,
            }
            for path in files
        ]
        manifest = {
            "format": EXPORT_FORMAT,
            "format_version": EXPORT_FORMAT_VERSION,
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source_project": str(self.root.parent),
            "root": root_key,
            "target_count": sum(
                1
                for path in files
                if path.name.startswith("tgt_") and path.suffix == ".yaml"
            ),
            "files": entries,
        }
        stream = io.StringIO()
        self._yaml.dump(manifest, stream)

        try:
            with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("manifest.yaml", stream.getvalue())
                for path in files:
                    archive.write(
                        path, f"payload/{path.relative_to(self.root).as_posix()}"
                    )
        except OSError as exc:
            dest.unlink(missing_ok=True)
            raise LibraryError(f"cannot write archive {dest}: {exc}") from exc
        return dest

    def _is_exportable(self, path: Path) -> bool:
        """Return False for temp files, derived indexes and dot-directories."""
        rel = path.relative_to(self.root)
        if any(part.startswith(".") for part in rel.parts):
            return False
        return not (path.name.endswith(".tmp") or path.name == "_index.yaml")

    def import_(
        self,
        archive: str | Path,
        *,
        group: str | None = None,
        conflict: str = "merge",
    ) -> ImportResult:
        """Import a package produced by :meth:`export` (DESIGN.md §9.5).

        Conflict semantics:

        - ``merge`` (default, safe): colliding ids are remapped to a fresh id
          range and every intra-package reference follows the new id; clashing
          names get a `` (2)`` suffix. Nothing already in the library is lost.
        - ``skip``: targets whose id (or name) already exists are skipped.
        - ``overwrite``: same-id targets inside the same group are replaced;
          ids living in another group are rejected (would create duplicates).

        Args:
            archive: Zip produced by :meth:`export`.
            group: Destination group (``browser/shared/purchase``); defaults to
                the package's recorded root.
            conflict: ``merge`` / ``skip`` / ``overwrite``.

        Returns:
            Import summary (imported refs, skipped refs, id mapping).

        Raises:
            LibraryError: On a corrupt package, checksum mismatch, unsafe path,
                invalid YAML, or a conflict that cannot be resolved.
        """
        if conflict not in CONFLICT_MODES:
            raise LibraryError(
                f"invalid conflict mode {conflict!r}; expected one of {CONFLICT_MODES}"
            )
        # Re-scan first: the caller may have edited the library on disk since the
        # instance was created, and id planning must see the real current state.
        self.refresh()
        source = Path(archive)
        blobs, package_root = self._read_package(source)

        if group is not None:
            dest_root = tuple(self.check_group_path(group))
            if not package_root:
                raise LibraryError(
                    "this package contains the whole library; import it without --group"
                )
            if package_root.split("/")[0] != dest_root[0]:
                raise LibraryError(
                    f"kind mismatch: package is {package_root.split('/')[0]!r}, "
                    f"destination is {dest_root[0]!r}"
                )
        else:
            dest_root = tuple(package_root.split("/")) if package_root else ()
        if dest_root:
            self.check_group_path("/".join(dest_root))

        planned, skipped = self._plan_import(
            blobs, package_root, dest_root, conflict
        )
        if not planned and not skipped:
            raise LibraryError(f"package {source} contains no importable targets")

        id_map: dict[str, str] = {}
        for item in planned:
            id_map.setdefault(item.old_id, item.new_id)

        writes: dict[str, bytes] = {}
        for item in planned:
            raw = item.raw
            raw["id"] = item.new_id
            raw["name"] = item.name
            for strategy in raw.get("strategies") or []:
                if not isinstance(strategy, Mapping):
                    continue
                ref = strategy.get("ref")
                if isinstance(ref, str) and ref in id_map:
                    strategy["ref"] = id_map[ref]
            capture = raw.get("capture")
            if isinstance(capture, Mapping) and capture.get("screenshot"):
                shot = str(capture["screenshot"])
                renamed = _renamed_shot(shot, item.old_id, item.new_id)
                if renamed != shot:
                    capture["screenshot"] = renamed
            writes[f"{item.dest_group}/{item.new_id}.yaml"] = self._dump_text(
                raw
            ).encode("utf-8")

        for path, data in blobs.items():
            rel = PurePosixPath(path).relative_to("payload").parts
            dest_parts = _destination_parts(rel, package_root, dest_root)
            name = dest_parts[-1]
            if name == "_group.yaml":
                dest_rel = "/".join(dest_parts)
                if conflict != "overwrite" and (self.root / dest_rel).exists():
                    continue
                writes[dest_rel] = data
                continue
            if name.startswith("tgt_") and name.endswith(".yaml"):
                continue  # rewritten above (id/ref/name may change)
            if dest_parts[-2:-1] == ("shots",):
                stem, suffix = PurePosixPath(name).stem, PurePosixPath(name).suffix
                new_id = id_map.get(stem)
                if new_id and new_id != stem:
                    dest_parts = (*dest_parts[:-1], f"{new_id}{suffix}")
            writes["/".join(dest_parts)] = data

        if writes:
            self._commit_import(writes)
        imported = [f"{item.dest_group}/{item.name}" for item in planned]
        return ImportResult(
            archive=source,
            root="/".join(dest_root),
            imported=imported,
            skipped=skipped,
            id_map=id_map,
        )

    def _read_package(self, source: Path) -> tuple[dict[str, bytes], str]:
        """Read and fully verify a package before any write happens."""
        try:
            with zipfile.ZipFile(source) as archive:
                names = archive.namelist()
                for name in names:
                    _check_member_name(name)
                if "manifest.yaml" not in names:
                    raise LibraryError(
                        f"invalid package {source}: manifest.yaml is missing"
                    )
                try:
                    manifest = (
                        self._yaml.load(archive.read("manifest.yaml").decode("utf-8"))
                        or {}
                    )
                except Exception as exc:
                    raise LibraryError(
                        f"invalid manifest in {source}: {exc}"
                    ) from exc

                if manifest.get("format") != EXPORT_FORMAT:
                    raise LibraryError(
                        f"not an elementrpa library package: format="
                        f"{manifest.get('format')!r}"
                    )
                version = int(manifest.get("format_version") or 0)
                if version != EXPORT_FORMAT_VERSION:
                    raise LibraryError(
                        f"unsupported package version {version}; "
                        f"this build reads version {EXPORT_FORMAT_VERSION}"
                    )

                entries = manifest.get("files")
                if not isinstance(entries, list) or not entries:
                    raise LibraryError(f"manifest in {source} lists no files")
                listed: dict[str, Mapping[str, Any]] = {}
                for entry in entries:
                    path = str(entry.get("path") or "")
                    if not path.startswith("payload/"):
                        raise LibraryError(
                            f"manifest entry outside payload/: {path!r}"
                        )
                    listed[path] = entry

                payload = {
                    name
                    for name in names
                    if name.startswith("payload/") and not name.endswith("/")
                }
                if payload != set(listed):
                    missing = sorted(set(listed) - payload)
                    extra = sorted(payload - set(listed))
                    raise LibraryError(
                        "package contents do not match manifest "
                        f"(missing={missing[:3]}, unlisted={extra[:3]})"
                    )

                blobs: dict[str, bytes] = {}
                for path, entry in listed.items():
                    data = archive.read(path)
                    digest = _sha256_bytes(data)
                    expected = str(entry.get("sha256") or "")
                    if digest != expected:
                        raise LibraryError(
                            f"checksum mismatch for {path}: "
                            f"expected {expected[:12]}…, got {digest[:12]}…"
                        )
                    blobs[path] = data
                return blobs, str(manifest.get("root") or "").strip("/")
        except zipfile.BadZipFile as exc:
            raise LibraryError(f"not a zip archive: {source}") from exc
        except OSError as exc:
            raise LibraryError(f"cannot read package {source}: {exc}") from exc

    def _plan_import(
        self,
        blobs: Mapping[str, bytes],
        package_root: str,
        dest_root: tuple[str, ...],
        conflict: str,
    ) -> tuple[list[_PlannedTarget], list[str]]:
        """Decide destination group, id and name for every target in a package."""
        planned: list[_PlannedTarget] = []
        skipped: list[str] = []
        used_ids = set(self._by_id)
        seen_package_ids: set[str] = set()
        next_number = self._max_id_number()
        taken_names: dict[str, set[str]] = {}

        def alloc_id() -> str:
            nonlocal next_number
            while True:
                next_number += 1
                candidate = f"tgt_{next_number:06d}"
                if candidate not in used_ids:
                    return candidate

        for path in sorted(blobs):
            name = PurePosixPath(path).name
            if not (name.startswith("tgt_") and name.endswith(".yaml")):
                continue
            try:
                raw = self._yaml.load(blobs[path].decode("utf-8")) or {}
                target = Target.model_validate(raw)
            except Exception as exc:
                raise LibraryError(f"invalid target in package: {path}: {exc}") from exc

            rel = PurePosixPath(path).relative_to("payload").parts
            dest_parts = _destination_parts(rel, package_root, dest_root)
            dest_group = "/".join(dest_parts[:-1])
            if not dest_group:
                raise LibraryError(f"target outside a group in package: {path}")
            self.check_group_path(dest_group)

            names = taken_names.setdefault(
                dest_group, {item.name for item in self.child_targets(dest_group)}
            )
            old_id = target.id
            duplicate = old_id in seen_package_ids
            collision = old_id in used_ids or duplicate

            if collision and conflict == "skip":
                skipped.append(f"{dest_group}/{target.name}")
                seen_package_ids.add(old_id)
                continue

            if collision and conflict == "overwrite":
                existing = self._files.get(old_id)
                existing_group = (
                    existing.parent.relative_to(self.root).as_posix()
                    if existing is not None
                    else ""
                )
                if existing_group != dest_group:
                    raise LibraryError(
                        f"id {old_id!r} already exists in {existing_group!r}; "
                        "overwrite only works inside the same group — "
                        "use --conflict merge to import as a copy"
                    )
                new_id = old_id
            elif collision:
                new_id = alloc_id()
            else:
                new_id = old_id

            new_name = target.name
            if new_name in names:
                existing = next(
                    (
                        item
                        for item in self.child_targets(dest_group)
                        if item.name == new_name
                    ),
                    None,
                )
                same_target = existing is not None and existing.id == new_id
                if same_target and conflict != "skip":
                    new_name = target.name  # overwriting the same element
                elif conflict == "skip":
                    skipped.append(f"{dest_group}/{target.name}")
                    seen_package_ids.add(old_id)
                    continue
                elif conflict == "merge":
                    new_name = _unique_name(new_name, names)
                else:
                    raise LibraryError(
                        f"name {new_name!r} already exists in {dest_group!r} "
                        "with a different id — use --conflict merge"
                    )

            planned.append(
                _PlannedTarget(
                    raw=raw,
                    old_id=old_id,
                    new_id=new_id,
                    name=new_name,
                    dest_group=dest_group,
                )
            )
            used_ids.add(new_id)
            seen_package_ids.add(old_id)
            names.add(new_name)

        return planned, skipped

    def _max_id_number(self) -> int:
        """Highest numeric part of the existing ``tgt_NNNNNN`` ids."""
        highest = 0
        for target_id in self._by_id:
            match = re.fullmatch(r"tgt_(\d+)", target_id)
            if match:
                highest = max(highest, int(match.group(1)))
        return highest

    def _commit_import(self, writes: Mapping[str, bytes]) -> None:
        """Write staged files, backing up originals so failures can roll back."""
        if not writes:
            raise LibraryError("package contains no importable files")
        stage = self.root / f".import-{uuid4().hex}"
        new_root = stage / "new"
        backup_root = stage / "backup"
        moved: list[Path] = []
        backups: list[tuple[Path, Path]] = []
        try:
            for rel_dest, data in writes.items():
                staged = new_root / rel_dest
                staged.parent.mkdir(parents=True, exist_ok=True)
                staged.write_bytes(data)

            for rel_dest in sorted(writes):
                dest = self.root / rel_dest
                dest.parent.mkdir(parents=True, exist_ok=True)
                if dest.exists():
                    backup = backup_root / rel_dest
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(dest, backup)
                    backups.append((dest, backup))
                os.replace(new_root / rel_dest, dest)
                moved.append(dest)
        except OSError as exc:
            for path in moved:
                path.unlink(missing_ok=True)
            for dest, backup in reversed(backups):
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(backup, dest)
                except OSError:  # pragma: no cover - best effort rollback
                    pass
            raise LibraryError(f"import failed while writing files: {exc}") from exc
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        self.refresh()

    # -------------------------------------------------------------------- audit

    def audit(self) -> list[str]:
        """Scan the whole library and return a list of problems (empty if healthy).

        Checks (DESIGN.md §9.3): empty strategy chain, missing screenshot asset,
        missing template file, dangling image-strategy reference, engine/kind
        mismatch.
        """
        problems: list[str] = []
        for target in self.all_targets():
            path = self._files.get(target.id)
            base = path.parent if path is not None else self.root

            if not target.strategies:
                problems.append(f"{target.id} ({target.name}): empty strategy chain")

            if target.capture and target.capture.screenshot:
                shot = base / target.capture.screenshot
                if not shot.is_file():
                    problems.append(
                        f"{target.id} ({target.name}): screenshot missing -> {shot}"
                    )

            for idx, strategy in enumerate(target.strategies):
                if strategy.engine is Engine.IMAGE:
                    if idx != len(target.strategies) - 1:
                        problems.append(
                            f"{target.id} ({target.name}): strategy #{idx} uses the "
                            "image engine but is not the last strategy "
                            "(it is the cross-library fallback)"
                        )
                    if strategy.ref not in self._by_id:
                        problems.append(
                            f"{target.id} ({target.name}): strategy #{idx} refs "
                            f"unknown image target {strategy.ref!r}"
                        )
                elif strategy.engine is Engine.TEMPLATE:
                    if target.kind.value != "image":
                        problems.append(
                            f"{target.id} ({target.name}): strategy #{idx} uses the "
                            "template engine, which needs kind=image"
                        )
                        continue
                    for variant in strategy.template_payload.templates:
                        template = base / variant.file
                        if not template.is_file():
                            problems.append(
                                f"{target.id} ({target.name}): strategy #{idx} "
                                f"template missing -> {template}"
                            )
        return problems


class GroupView:
    """Object-style access over a library subtree (DESIGN.md §9.2.2).

    A group exposes its children as attributes (or items when the name is not a
    valid Python identifier), so scripts can read like a path expression::

        lib = ElementLibrary("library")
        lib.browser.poc.login.登录按钮.name          # -> "登录按钮"
        lib.browser.poc["login"]["登录按钮"]          # same target
        rpa.elements.browser.poc.login.登录按钮.click()

    Attribute lookup falls back to the child name only when no real method
    matches, so ``groups()`` / ``targets()`` / ``ref`` are never shadowed.

    Args:
        library: Owning library.
        parts: Group path segments, e.g. ``("browser", "poc", "login")``.
        factory: Optional leaf mapper (the action layer wraps targets in
            element proxies); defaults to returning the ``Target`` itself.
    """

    __slots__ = ("_factory", "_library", "_parts")

    def __init__(
        self,
        library: ElementLibrary,
        parts: Sequence[str] = (),
        factory: Callable[[Target], Any] | None = None,
    ) -> None:
        self._library = library
        self._parts = tuple(parts)
        self._factory = factory or (lambda target: target)

    # ------------------------------------------------------------- properties

    @property
    def ref(self) -> str:
        """Group path such as ``browser/poc/login`` (empty for the root)."""
        return "/".join(self._parts)

    # --------------------------------------------------------------- accessors

    def __getitem__(self, name: str) -> GroupView | Any:
        """Return a child group, or a target when the name is a leaf."""
        if not isinstance(name, str):
            raise TypeError(f"group keys must be str, got {type(name)!r}")
        prefix = "/".join((*self._parts, name))

        if prefix in self._library.group_prefixes():
            return GroupView(self._library, prefix.split("/"), self._factory)

        target = self._library._by_ref.get(prefix)
        if target is not None:
            return self._factory(self._library._reload_if_stale(target))

        raise KeyError(f"no group or target at {prefix!r}")

    def target(self, name: str) -> Any:
        """Return this group's target explicitly (disambiguates group names).

        Args:
            name: Target name inside this group.

        Returns:
            The wrapped target (``Target`` or action-layer proxy).

        Raises:
            KeyError: When no target with that name exists here.
        """
        prefix = "/".join((*self._parts, name))
        target = self._library._by_ref.get(prefix)
        if target is None:
            raise KeyError(f"no target at {prefix!r}")
        return self._factory(self._library._reload_if_stale(target))

    def __getattr__(self, name: str) -> GroupView | Any:
        """Attribute sugar for :meth:`__getitem__` (``lib.browser.poc...``)."""
        if name.startswith("_"):
            raise AttributeError(name)
        try:
            return self[name]
        except KeyError:
            raise AttributeError(
                f"{self.ref or '<root>'} has no child named {name!r}; "
                f"groups={self.groups()} targets={[t.name for t in self.targets()]}"
            ) from None

    def __dir__(self) -> list[str]:
        return sorted(set(super().__dir__()) | set(self.groups()))

    # ----------------------------------------------------------------- listing

    def groups(self) -> list[str]:
        """Direct child group names."""
        return self._library.child_groups(self.ref)

    def targets(self) -> list[Target]:
        """Targets stored directly in this group."""
        return self._library.child_targets(self.ref)

    def all_targets(self) -> list[Target]:
        """Every target in this subtree (recursive)."""
        return self._library.leaves_under(self.ref)

    def __iter__(self) -> Iterator[GroupView | Any]:
        """Iterate child groups first, then this group's targets."""
        for name in self.groups():
            yield GroupView(self._library, (*self._parts, name), self._factory)
        for target in self.targets():
            yield self._factory(target)

    def __len__(self) -> int:
        return len(self.all_targets())

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and (
            name in self.groups() or name in {t.name for t in self.targets()}
        )

    def __repr__(self) -> str:
        return (
            f"GroupView(ref={self.ref!r}, groups={self.groups()}, "
            f"targets={[t.name for t in self.targets()]})"
        )


def _sha256_bytes(data: bytes) -> str:
    """Return the hex SHA256 of ``data``."""
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    """Return the hex SHA256 of a file, streamed in 1 MiB chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _check_member_name(name: str) -> None:
    """Reject zip members that could escape the library directory.

    Raises:
        LibraryError: On absolute paths, ``..`` segments or backslashes.
    """
    parts = PurePosixPath(name).parts
    if name.startswith("/") or ".." in parts or "\\" in name:
        raise LibraryError(f"unsafe path in package: {name!r}")


def _destination_parts(
    rel: Sequence[str],
    package_root: str,
    dest_root: Sequence[str],
) -> tuple[str, ...]:
    """Map a payload-relative path to its destination path inside the library.

    Args:
        rel: Path parts relative to ``payload/`` (filename included).
        package_root: Group root recorded in the manifest (``""`` for whole library).
        dest_root: Destination group parts (may be empty).

    Returns:
        Destination parts including the filename.

    Raises:
        LibraryError: When the payload does not live under the recorded root.
    """
    if package_root:
        root_parts = tuple(package_root.split("/"))
        if tuple(rel[: len(root_parts)]) != root_parts:
            raise LibraryError(
                f"package path {('/'.join(rel))!r} is outside its root {package_root!r}"
            )
        rest = tuple(rel[len(root_parts) :])
    else:
        rest = tuple(rel)
    return (*dest_root, *rest)


def _renamed_shot(shot: str, old_id: str, new_id: str) -> str:
    """Rename ``shots/<old_id>.png`` when an imported target gets a new id."""
    if old_id == new_id:
        return shot
    path = PurePosixPath(shot)
    if path.stem != old_id:
        return shot
    return str(path.with_name(f"{new_id}{path.suffix}"))


def _unique_name(name: str, taken: set[str]) -> str:
    """Return ``name`` or ``name (2)`` / ``(3)`` … not present in ``taken``."""
    if name not in taken:
        return name
    index = 2
    while f"{name} ({index})" in taken:
        index += 1
    return f"{name} ({index})"


def _plain(value: Any) -> Any:
    """Convert ruamel round-trip containers into plain Python structures.

    Args:
        value: Any value possibly containing ``CommentedMap`` / ``CommentedSeq``.

    Returns:
        Deep-converted value (dict / list / scalar) for pydantic validation.
    """
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return [_plain(item) for item in value]
    return value
