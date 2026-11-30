"""UI state persistence (ROADMAP UX-05): tolerant load, atomic save."""

from __future__ import annotations

import json
from pathlib import Path

from elementrpa.picker.state import DEFAULT_COLUMNS, PickerState


def test_defaults_when_file_missing(tmp_path: Path) -> None:
    state = PickerState.load(tmp_path / "nope.json")
    assert state.geometry is None
    assert state.sash is None
    assert state.columns == DEFAULT_COLUMNS


def test_defaults_when_file_corrupt(tmp_path: Path) -> None:
    path = tmp_path / "ui.json"
    path.write_text("{not json", encoding="utf-8")
    state = PickerState.load(path)
    assert state.columns == DEFAULT_COLUMNS
    assert state.geometry is None


def test_defaults_when_json_is_not_an_object(tmp_path: Path) -> None:
    path = tmp_path / "ui.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")
    assert PickerState.load(path).columns == DEFAULT_COLUMNS


def test_invalid_fields_fall_back_individually(tmp_path: Path) -> None:
    path = tmp_path / "ui.json"
    path.write_text(
        json.dumps(
            {
                "geometry": "not-a-size",
                "sash": "wide",
                "columns": {"idx": 0, "engine": 120, "value": "big", "unknown": 999},
            }
        ),
        encoding="utf-8",
    )
    state = PickerState.load(path)
    assert state.geometry is None
    assert state.sash is None
    assert state.columns == {"idx": 36, "engine": 120, "value": 460}


def test_bool_is_not_accepted_as_width(tmp_path: Path) -> None:
    path = tmp_path / "ui.json"
    path.write_text(json.dumps({"columns": {"idx": True}}), encoding="utf-8")
    assert PickerState.load(path).columns["idx"] == DEFAULT_COLUMNS["idx"]


def test_round_trip_creates_parent_dirs(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "nested" / "ui.json"
    saved = PickerState(
        geometry="1180x760+40+20", sash=321, columns={"idx": 40, "engine": 100, "value": 500}
    )
    assert saved.save(path) is True
    assert path.is_file()

    loaded = PickerState.load(path)
    assert loaded.geometry == "1180x760+40+20"
    assert loaded.sash == 321
    assert loaded.columns == {"idx": 40, "engine": 100, "value": 500}


def test_save_swallows_os_errors(tmp_path: Path) -> None:
    # A directory where the file should be makes the write fail on every OS.
    blocked = tmp_path / "ui.json"
    blocked.mkdir()
    assert PickerState().save(blocked) is False


def test_version_is_written(tmp_path: Path) -> None:
    path = tmp_path / "ui.json"
    PickerState(sash=200).save(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert payload["sash"] == 200
