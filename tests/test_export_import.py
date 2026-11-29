"""Library export/import, group operations and screenshots (no browser needed)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from elementrpa.core.errors import LibraryError
from elementrpa.library.library import ElementLibrary

PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-body"


def _target(
    target_id: str,
    name: str,
    *,
    kind: str = "browser",
    strategies: list[dict] | None = None,
) -> dict:
    return {
        "id": target_id,
        "name": name,
        "kind": kind,
        "strategies": strategies or [{"engine": "css", "value": "#x"}],
    }


def _write(library_root: Path, group: str, payload: dict) -> Path:
    folder = library_root / group
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{payload['id']}.yaml"
    # JSON is valid YAML and keeps Chinese readable.
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _make_library(root: Path) -> ElementLibrary:
    (root / "library").mkdir(parents=True, exist_ok=True)
    return ElementLibrary(root / "library")


@pytest.fixture()
def source(tmp_path: Path) -> ElementLibrary:
    """A small library with an image target referenced by a browser target."""
    lib = _make_library(tmp_path / "source")
    _write(
        lib.root,
        "image/icons",
        _target("tgt_000900", "登录图标", kind="image"),
    )
    _write(
        lib.root,
        "browser/poc/login",
        _target(
            "tgt_000001",
            "登录按钮",
            strategies=[
                {"engine": "role", "value": {"role": "button", "name": "登录"}},
                {"engine": "image", "ref": "tgt_000900"},
            ],
        ),
    )
    (lib.root / "browser/poc/login/_group.yaml").write_text(
        "title: 登录表单\n", encoding="utf-8"
    )
    (lib.root / "browser/poc/login/shots").mkdir()
    (lib.root / "browser/poc/login/shots/tgt_000001.png").write_bytes(PNG)
    lib.refresh()
    lib.attach_screenshot("tgt_000001", PNG)
    return lib


def test_group_title(source: ElementLibrary) -> None:
    assert source.group_title("browser/poc/login") == "登录表单"
    assert source.group_title("browser/poc") is None


def test_create_target_with_screenshot(source: ElementLibrary) -> None:
    from elementrpa.core.models import Target

    created = source.create_target(
        "browser/poc/login",
        Target(
            id="",
            name="带截图元素",
            kind="browser",
            strategies=[{"engine": "css", "value": "#y"}],
        ),
        screenshot=PNG,
    )
    shot = source.path_of(created).parent / (created.capture.screenshot or "")
    assert shot.is_file()
    assert shot.read_bytes() == PNG
    assert source.audit() == []


def test_attach_screenshot_updates_yaml(source: ElementLibrary) -> None:
    updated = source.attach_screenshot("tgt_000001", PNG)
    assert updated.capture is not None
    assert updated.capture.screenshot == "shots/tgt_000001.png"
    text = source.path_of(updated).read_text(encoding="utf-8")
    assert "shots/tgt_000001.png" in text


def test_export_then_import_remaps_ids_and_refs(
    source: ElementLibrary, tmp_path: Path
) -> None:
    archive = source.export(None, tmp_path / "all.zip")
    assert archive.is_file()

    dest = _make_library(tmp_path / "dest")
    _write(dest.root, "browser/dummy", _target("tgt_000900", "占位元素"))
    _write(dest.root, "browser/dummy", _target("tgt_000001", "另一个占位"))

    result = dest.import_(archive)
    assert len(result.imported) == 2
    assert result.remapped == 2  # both the image and the browser target collided

    image = dest.get("image/icons/登录图标")
    assert image.id != "tgt_000900"
    browser = dest.get("browser/poc/login/登录按钮")
    assert browser.id != "tgt_000001"
    assert browser.strategies[-1].ref == image.id

    # the screenshot follows the new id and the YAML points at the new name
    assert browser.capture is not None
    shot = dest.path_of(browser).parent / (browser.capture.screenshot or "")
    assert browser.capture.screenshot == f"shots/{browser.id}.png"
    assert shot.is_file()
    assert not (dest.path_of(browser).parent / "shots/tgt_000001.png").exists()
    assert dest.audit() == []


def test_import_twice_merge_suffixes_names(
    source: ElementLibrary, tmp_path: Path
) -> None:
    archive = source.export(None, tmp_path / "all.zip")
    dest = _make_library(tmp_path / "dest")
    dest.import_(archive)

    second = dest.import_(archive)
    assert second.remapped == 2
    names = {target.name for target in dest.leaves_under("browser/poc")}
    assert "登录按钮" in names
    assert "登录按钮 (2)" in names
    assert len(dest.leaves_under("image/icons")) == 2


def test_import_skip_leaves_existing_untouched(
    source: ElementLibrary, tmp_path: Path
) -> None:
    archive = source.export(None, tmp_path / "all.zip")
    dest = _make_library(tmp_path / "dest")
    dest.import_(archive)

    third = dest.import_(archive, conflict="skip")
    assert third.imported == []
    assert len(third.skipped) == 2
    assert len(dest.all_targets()) == 2


def test_import_overwrite_replaces_same_group(
    source: ElementLibrary, tmp_path: Path
) -> None:
    archive = source.export("browser/poc/login", tmp_path / "login.zip")
    dest = _make_library(tmp_path / "dest")
    dest.import_(archive, group="browser/poc/login")

    # change the package content, then overwrite the same id in the same group
    source.update_target(
        "tgt_000001", strategies=[{"engine": "css", "value": "#changed"}]
    )
    archive2 = source.export("browser/poc/login", tmp_path / "login2.zip")
    result = dest.import_(archive2, group="browser/poc/login", conflict="overwrite")
    assert result.remapped == 0
    assert dest.get("browser/poc/login/登录按钮").strategies[0].value == "#changed"


def test_import_rejects_checksum_mismatch(
    source: ElementLibrary, tmp_path: Path
) -> None:
    archive = source.export(None, tmp_path / "all.zip")
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(tampered, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.endswith("tgt_000001.yaml"):
                data = data.replace(b"tgt_000001", b"tgt_000002")
            dst.writestr(item, data)

    dest = _make_library(tmp_path / "dest")
    with pytest.raises(LibraryError, match="checksum mismatch"):
        dest.import_(tampered)
    assert dest.all_targets() == []


def test_import_rejects_unsafe_path(tmp_path: Path) -> None:
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as archive:
        archive.writestr("payload/../../evil.yaml", b"x")

    dest = _make_library(tmp_path / "dest")
    with pytest.raises(LibraryError, match="unsafe path"):
        dest.import_(bad)
    assert not (tmp_path / "evil.yaml").exists()


def test_import_rejects_unlisted_file(source: ElementLibrary, tmp_path: Path) -> None:
    archive = source.export(None, tmp_path / "all.zip")
    modified = tmp_path / "extra.zip"
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(modified, "w") as dst:
        for item in src.infolist():
            dst.writestr(item, src.read(item.filename))
        dst.writestr("payload/browser/poc/login/extra.yaml", b"id: tgt_x\n")

    dest = _make_library(tmp_path / "dest")
    with pytest.raises(LibraryError, match="do not match manifest"):
        dest.import_(modified)


def test_import_requires_group_for_multi_kind_package(
    source: ElementLibrary, tmp_path: Path
) -> None:
    archive = source.export(None, tmp_path / "all.zip")
    dest = _make_library(tmp_path / "dest")
    with pytest.raises(LibraryError, match="whole library"):
        dest.import_(archive, group="browser/shared")


def test_rename_group_moves_targets(source: ElementLibrary) -> None:
    old_path = source.path_of("browser/poc/login/登录按钮")
    source.rename_group("browser/poc/login", "browser/poc/signin")

    assert not old_path.exists()
    target = source.get("browser/poc/signin/登录按钮")
    assert source.path_of(target).is_file()
    assert source.group_title("browser/poc/signin") == "登录表单"

    with pytest.raises(LibraryError, match="already exists"):
        source.rename_group("browser/poc/signin", "browser/poc/signin")


def test_rename_group_rejects_kind_mismatch(source: ElementLibrary) -> None:
    with pytest.raises(LibraryError, match="kind mismatch"):
        source.rename_group("browser/poc/login", "desktop/poc/login")
