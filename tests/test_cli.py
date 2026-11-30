"""CLI wiring tests (no browser needed)."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from elementrpa.cli import app
from elementrpa.library.library import ElementLibrary

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def project(tmp_path: Path, project_root: Path) -> Path:
    """A throw-away copy of the project library."""
    dest = tmp_path / "proj"
    shutil.copytree(project_root / "library", dest / "library")
    return dest


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


def _invoke(runner: CliRunner, project: Path, *args: str):
    return runner.invoke(app, ["--project", str(project), *args])


def test_version_flag_reports_the_package_version(runner: CliRunner) -> None:
    """`--version` must work without a subcommand (release smoke test)."""
    from elementrpa import __version__

    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert f"elementrpa {__version__}" in result.output


def test_list_and_tree(runner: CliRunner, project: Path) -> None:
    listed = _invoke(runner, project, "lib", "list")
    assert listed.exit_code == 0
    assert "tgt_000001" in listed.output
    assert "browser/poc/login/登录按钮" in listed.output
    assert "desktop/shadowbot/指令搜索框" in listed.output, "桌面元素也要列出"
    # Count follows the library instead of a hard-coded number that breaks
    # every time an element is added.
    total = len(ElementLibrary(project / "library").all_targets())
    assert f"共 {total} 个元素" in listed.output

    tree = _invoke(runner, project, "lib", "tree")
    assert tree.exit_code == 0
    assert "PoC 验证 (poc)" in tree.output
    assert "登录表单 (login)" in tree.output
    assert "登录按钮  [tgt_000001]" in tree.output
    assert "影刀设计器 (shadowbot)" in tree.output


def test_list_json(runner: CliRunner, project: Path) -> None:
    result = _invoke(runner, project, "lib", "list", "browser/poc/login", "--json")
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert len(data) >= 3
    assert {item["name"] for item in data} >= {"登录按钮", "用户名输入框"}


def test_audit_clean(runner: CliRunner, project: Path) -> None:
    result = _invoke(runner, project, "lib", "audit")
    assert result.exit_code == 0
    assert "体检通过" in result.output


def test_audit_fails_on_broken_target(runner: CliRunner, project: Path) -> None:
    broken = project / "library/browser/poc/login/tgt_000099.yaml"
    broken.write_text(
        "id: tgt_000099\nname: 坏元素\nkind: browser\nstrategies: []\n",
        encoding="utf-8",
    )
    result = _invoke(runner, project, "lib", "audit")
    assert result.exit_code == 1
    assert "empty strategy chain" in result.output


def test_export_import_roundtrip(runner: CliRunner, project: Path, tmp_path: Path) -> None:
    archive = tmp_path / "orders.zip"
    exported = _invoke(
        runner, project, "lib", "export", "browser/poc/orders", "-o", str(archive)
    )
    assert exported.exit_code == 0, exported.output
    assert archive.is_file()
    with zipfile.ZipFile(archive) as zf:
        assert "manifest.yaml" in zf.namelist()

    imported = _invoke(
        runner, project, "lib", "import", str(archive), "--group", "browser/shared/orders"
    )
    assert imported.exit_code == 0, imported.output
    assert "id 重映射 5 个" in imported.output

    listed = _invoke(runner, project, "lib", "list", "browser/shared/orders", "--json")
    assert listed.exit_code == 0
    assert len(json.loads(listed.output)) == 5

    audit = _invoke(runner, project, "lib", "audit")
    assert audit.exit_code == 0, audit.output


def test_import_skip(runner: CliRunner, project: Path, tmp_path: Path) -> None:
    archive = tmp_path / "orders.zip"
    _invoke(runner, project, "lib", "export", "browser/poc/orders", "-o", str(archive))
    first = _invoke(
        runner, project, "lib", "import", str(archive), "--group", "browser/shared/orders"
    )
    assert first.exit_code == 0

    second = _invoke(
        runner,
        project,
        "lib",
        "import",
        str(archive),
        "--group",
        "browser/shared/orders",
        "--conflict",
        "skip",
    )
    assert second.exit_code == 0, second.output
    assert "跳过 5 个" in second.output


def test_import_rejects_tampered_package(
    runner: CliRunner, project: Path, tmp_path: Path
) -> None:
    archive = tmp_path / "orders.zip"
    _invoke(runner, project, "lib", "export", "browser/poc/orders", "-o", str(archive))

    tampered = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(tampered, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.endswith("tgt_000007.yaml"):
                data = data.replace(b"tgt_000007", b"tgt_000099")
            dst.writestr(item, data)

    result = _invoke(runner, project, "lib", "import", str(tampered))
    assert result.exit_code == 1
    assert "checksum mismatch" in result.output


def test_rename_group(runner: CliRunner, project: Path) -> None:
    result = _invoke(
        runner, project, "lib", "rename-group", "browser/poc/login", "browser/poc/signin"
    )
    assert result.exit_code == 0, result.output

    listed = _invoke(runner, project, "lib", "list")
    assert "browser/poc/signin/登录按钮" in listed.output
    assert "browser/poc/login/登录按钮" not in listed.output


def test_missing_library_exits_with_hint(runner: CliRunner, tmp_path: Path) -> None:
    result = _invoke(runner, tmp_path, "lib", "list")
    assert result.exit_code == 2
    assert "library" in result.output.lower()


# --------------------------------------------------------------------- img


def _add_image_target(project: Path) -> None:
    """Write one image element with a real PNG template into the copy."""
    import cv2
    import numpy as np

    group = project / "library" / "image" / "poc"
    (group / "tpl").mkdir(parents=True, exist_ok=True)
    (group / "_group.yaml").write_text("title: PoC 图片\n", encoding="utf-8")
    ok, buffer = cv2.imencode(".png", np.full((6, 10, 3), 200, dtype=np.uint8))
    assert ok
    (group / "tpl" / "box.png").write_bytes(buffer.tobytes())
    (group / "tgt_000200.yaml").write_text(
        "id: tgt_000200\n"
        "name: 图片按钮\n"
        "kind: image\n"
        "capture:\n"
        "  dpi_scale: 1.0\n"
        "  resolution: [1920, 1080]\n"
        "  theme: light\n"
        "strategies:\n"
        "  - engine: template\n"
        "    value:\n"
        "      templates:\n"
        "        - file: tpl/box.png\n"
        "          scale: 1.0\n",
        encoding="utf-8",
    )


def _fake_image_driver(found: bool, note: str | None = None):
    """Build a stand-in ``ImageDriver`` class for CLI tests."""
    from elementrpa.drivers import image as image_mod
    from elementrpa.drivers.desktop import Rect

    class FakeDriver:
        scale = 1.0
        last_note: str | None = None

        def __init__(self, base_dir: Path) -> None:
            self.base_dir = base_dir
            self.last_note = note

        def locate_first(self, target):
            if not found:
                return None
            return image_mod.ImageHandle(
                driver=self,
                rect=Rect(172, 165, 266, 189),
                score=0.97,
                template=target.strategies[0].template_payload.templates[0],
                strategy=target.strategies[0],
                strategy_index=0,
                matched=1,
            )

        def count(self, target) -> int:
            # The real driver re-searches here, which clears ``last_note`` —
            # the CLI must read the note before this call.
            self.last_note = None
            return 1 if found else 0

        def save_png(self, path, region=None) -> Path:
            return Path(path)

        def close(self) -> None:
            return None

    return FakeDriver


def test_img_match_reports_the_hit(
    runner: CliRunner, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add_image_target(project)
    from elementrpa.drivers import image as image_mod

    monkeypatch.setattr(image_mod, "ImageDriver", _fake_image_driver(found=True))
    result = _invoke(runner, project, "img", "match", "image/poc/图片按钮", "--json")

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["ok"] is True
    assert payload["rect"] == [172, 165, 266, 189]
    assert payload["matched"] == 1
    assert payload["template"] == "tpl/box.png"


def test_img_match_exits_1_when_nothing_matches(
    runner: CliRunner, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add_image_target(project)
    from elementrpa.drivers import image as image_mod

    monkeypatch.setattr(image_mod, "ImageDriver", _fake_image_driver(found=False))
    result = _invoke(runner, project, "img", "match", "image/poc/图片按钮")

    assert result.exit_code == 1
    assert "未命中" in result.output


def test_img_match_reports_the_hint_diagnostic_on_a_miss(
    runner: CliRunner, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A look-alike outside the grab window must be explained, not clicked."""
    _add_image_target(project)
    element = project / "library/image/poc/tgt_000200.yaml"
    element.write_text(
        element.read_text(encoding="utf-8").replace(
            "  theme: light\n",
            "  theme: light\n"
            "  rect:\n"
            "    - 86\n"
            "    - 506\n"
            "    - 281\n"
            "    - 540\n",
        ),
        encoding="utf-8",
    )
    from elementrpa.drivers import image as image_mod

    note = "抓取位置附近最高分 0.422（阈值 0.85）；全屏最高分 0.978 @ (917, 340, 1112, 374) 已忽略"
    monkeypatch.setattr(
        image_mod, "ImageDriver", _fake_image_driver(found=False, note=note)
    )
    result = _invoke(runner, project, "img", "match", "image/poc/图片按钮")

    assert result.exit_code == 1
    assert "全屏最高分 0.978" in result.output
    assert "(86, 506, 281, 540)" in result.output
    assert "hint: false" in result.output


def test_img_match_rejects_a_non_image_target(
    runner: CliRunner, project: Path
) -> None:
    result = _invoke(runner, project, "img", "match", "browser/poc/login/登录按钮")

    assert result.exit_code == 2
    assert "img match 只处理 image 元素" in result.output


def test_audit_reports_a_missing_template(runner: CliRunner, project: Path) -> None:
    _add_image_target(project)
    (project / "library/image/poc/tpl/box.png").unlink()

    result = _invoke(runner, project, "lib", "audit")

    assert result.exit_code == 1
    assert "template missing" in result.output
