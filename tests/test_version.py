"""Version resolution: bundled marker wins over package metadata.

The marker exists because of a real upgrade defect found by rehearsal, not by
reasoning: ``importlib.metadata`` keys off the dist-info **directory name**, and
a portable upgrade copies files in without deleting anything. Dropping 0.7.0 on
top of 0.6.0 therefore leaves both ``element_select_rpa-0.6.0.dist-info`` and
``...-0.7.0.dist-info`` in place, and ``--version`` kept reporting 0.6.0.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import elementrpa


def test_marker_wins_over_metadata(tmp_path: Path) -> None:
    marker = tmp_path / "_version.txt"
    marker.write_text("9.9.9\n", encoding="utf-8")

    assert elementrpa._resolve_version(marker) == "9.9.9"


def test_marker_is_trimmed(tmp_path: Path) -> None:
    marker = tmp_path / "_version.txt"
    marker.write_text("  1.2.3  \r\n", encoding="utf-8")

    assert elementrpa._resolve_version(marker) == "1.2.3"


def test_absent_marker_falls_back_to_metadata(tmp_path: Path) -> None:
    """源码运行时没有 marker，必须回退到 dist-info，拿到的就是真实版本。"""
    resolved = elementrpa._resolve_version(tmp_path / "_version.txt")

    assert resolved == elementrpa._pkg_version("element-select-rpa")
    assert resolved != "0.0.0+unknown"


def test_empty_marker_falls_back_to_metadata(tmp_path: Path) -> None:
    marker = tmp_path / "_version.txt"
    marker.write_text("   \n", encoding="utf-8")

    assert elementrpa._resolve_version(marker) == elementrpa._pkg_version(
        "element-select-rpa"
    )


def test_unreadable_marker_falls_back(tmp_path: Path) -> None:
    """目录而不是文件：读它必然失败，不能因此让 import 炸掉。"""
    marker = tmp_path / "_version.txt"
    marker.mkdir()

    assert elementrpa._resolve_version(marker) == elementrpa._pkg_version(
        "element-select-rpa"
    )


def test_public_version_is_resolved_at_import() -> None:
    assert elementrpa.__version__ == elementrpa._pkg_version("element-select-rpa")


@pytest.mark.parametrize("value", ["0.7.0", "0.7.0-rc1", "1.0.0+build.5"])
def test_marker_accepts_pep440_forms(tmp_path: Path, value: str) -> None:
    marker = tmp_path / "_version.txt"
    marker.write_text(value, encoding="utf-8")

    assert elementrpa._resolve_version(marker) == value
