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

import io
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedSeq

from elementrpa.core.errors import DuplicateName, LibraryError, TargetNotFound
from elementrpa.core.models import Engine, Target

KINDS = ("browser", "desktop", "image")
TARGET_GLOB = "tgt_*.yaml"

#: Directory segments must be ASCII and shell/git friendly.
GROUP_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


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
            raise LibraryError(f"library root does not exist: {self.root}")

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

    def create_target(self, group: str, target: Target) -> Target:
        """Create a new target file under ``group`` (``kind/group[/subgroup]``).

        Args:
            group: Group path, e.g. ``"browser/采购系统/登录页"``.
            target: Target payload; an empty ``id`` triggers auto-allocation.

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
            # Rewrite the sequence in place when possible so comments attached
            # to the "strategies" node survive the round-trip.
            existing = data.get("strategies")
            if isinstance(existing, CommentedSeq):
                existing.clear()
                for item in strategies:
                    existing.append(dict(item))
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

    # -------------------------------------------------------------------- audit

    def audit(self) -> list[str]:
        """Scan the whole library and return a list of problems (empty if healthy).

        Checks (DESIGN.md §9.3): empty strategy chain, missing screenshot asset,
        dangling image-strategy reference, engine/kind mismatch.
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
                    if strategy.ref not in self._by_id:
                        problems.append(
                            f"{target.id} ({target.name}): strategy #{idx} refs "
                            f"unknown image target {strategy.ref!r}"
                        )
                elif target.kind.value == "browser" and strategy.engine.value == "image":
                    problems.append(
                        f"{target.id} ({target.name}): image engine needs kind=image"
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
