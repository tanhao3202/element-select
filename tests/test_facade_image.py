"""Facade routing for image targets (IMG-01): ``count`` works, actions wait for IMG-02.

The image driver is replaced by a recorder so these tests need neither a screen
nor OpenCV, and prove that image targets never touch the browser driver.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from elementrpa import RPA
from elementrpa.core.errors import UnsupportedAction
from elementrpa.core.models import Engine, Kind, Strategy, Target
from elementrpa.core.result import ActionResult
from elementrpa.library.library import ElementLibrary

GROUP = "image/poc"


class FakeImageDriver:
    """Records calls instead of grabbing the screen."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = Path(base_dir)
        self.calls: list[tuple[str, Any]] = []
        self.closed = False

    def count(self, target: Target) -> int:
        self.calls.append(("count", target))
        return 2

    def click(self, target: Target, *, timeout_ms: int | None = None) -> ActionResult:
        self.calls.append(("click", target))
        return ActionResult(
            action="click",
            target=target.name,
            engine="template",
            strategy_index=0,
            matched=1,
            elapsed_ms=1.0,
        )

    def locate_first(self, target: Target) -> None:
        self.calls.append(("locate_first", target))

    def close(self) -> None:
        self.closed = True


def _no_browser(self: RPA) -> Any:
    raise AssertionError("image targets must not reach the browser driver")


@pytest.fixture()
def rpa(project_root: Path, tmp_path: Path) -> RPA:
    """Session over a throw-away library holding one image element."""
    lib_root = tmp_path / "library" / "image" / "poc"
    lib_root.mkdir(parents=True)
    (lib_root / "_group.yaml").write_text("title: PoC 图片\n", encoding="utf-8")
    (lib_root / "tpl").mkdir()
    (lib_root / "tpl" / "box.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    library = ElementLibrary(tmp_path / "library")
    library.create_target(
        GROUP,
        Target(
            id="",
            name="搜索指令框",
            kind=Kind.IMAGE,
            strategies=[
                Strategy(
                    engine=Engine.TEMPLATE,
                    value={"templates": [{"file": "tpl/box.png"}]},
                )
            ],
        ),
    )
    session = RPA(tmp_path)
    yield session
    session.close()


def _image_target() -> Target:
    """Image target that is *not* registered in the library."""
    return Target(
        id="tgt_900002",
        name="搜索指令框",
        kind=Kind.IMAGE,
        strategies=[
            Strategy(
                engine=Engine.TEMPLATE,
                value={"templates": [{"file": "tpl/box.png"}]},
            )
        ],
    )


@pytest.fixture()
def fake(monkeypatch: pytest.MonkeyPatch) -> list[FakeImageDriver]:
    """Replace the image driver factory and poison the browser property."""
    created: list[FakeImageDriver] = []

    def factory(base_dir: Path) -> FakeImageDriver:
        driver = FakeImageDriver(base_dir)
        created.append(driver)
        return driver

    monkeypatch.setattr("elementrpa.actions.api.ImageDriver", factory)
    monkeypatch.setattr(RPA, "browser", property(_no_browser))
    return created


def test_count_routes_to_the_image_driver(
    rpa: RPA, fake: list[FakeImageDriver]
) -> None:
    assert rpa.count(f"{GROUP}/搜索指令框") == 2
    assert [name for name, _ in fake[0].calls] == ["count"]


def test_driver_is_rooted_at_the_element_folder(
    rpa: RPA, fake: list[FakeImageDriver], tmp_path: Path
) -> None:
    rpa.count(f"{GROUP}/搜索指令框")
    assert fake[0].base_dir == tmp_path / "library" / "image" / "poc"


def test_driver_is_reused_for_the_same_folder(
    rpa: RPA, fake: list[FakeImageDriver]
) -> None:
    rpa.count(f"{GROUP}/搜索指令框")
    rpa.count(f"{GROUP}/搜索指令框")
    assert len(fake) == 1, "same folder must reuse one capture backend"


def test_click_routes_to_the_image_driver(
    rpa: RPA, fake: list[FakeImageDriver]
) -> None:
    result = rpa.click(f"{GROUP}/搜索指令框")

    assert [name for name, _ in fake[0].calls] == ["click"]
    assert result.engine == "template"
    assert result.action == "click"


def test_input_on_an_image_target_is_refused(
    rpa: RPA, fake: list[FakeImageDriver]
) -> None:
    with pytest.raises(UnsupportedAction, match="图像"):
        rpa.input(f"{GROUP}/搜索指令框", "x")


def test_close_releases_the_capture_backend(
    rpa: RPA, fake: list[FakeImageDriver]
) -> None:
    rpa.count(f"{GROUP}/搜索指令框")
    rpa.close()
    assert fake[0].closed is True
