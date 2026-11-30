"""Tabular data readers for data-driven runs (DESIGN.md §16.8).

The rules that matter: text stays text (``0012`` must not become ``12``), the
Excel BOM must not leak into a column name, and a missing column is reported
*before* the first row runs.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from elementrpa.core.data import DataTable, check_columns, read_table
from elementrpa.core.errors import FlowInvalid


def _csv(path: Path, rows: list[list[str]], *, bom: bool = False) -> Path:
    text = "\n".join(",".join(cell for cell in row) for row in rows) + "\n"
    path.write_text(("\ufeff" if bom else "") + text, encoding="utf-8")
    return path


def test_csv_values_stay_text(tmp_path: Path) -> None:
    path = _csv(tmp_path / "rows.csv", [["order_no", "amount"], ["0012", "100"]])
    table = read_table(path)

    assert table.columns == ["order_no", "amount"]
    assert table.rows[0].values == {"order_no": "0012", "amount": "100"}
    assert table.rows[0].index == 1


def test_csv_with_bom_does_not_pollute_the_first_column(tmp_path: Path) -> None:
    path = _csv(tmp_path / "rows.csv", [["user"], ["demo"]], bom=True)
    assert read_table(path).columns == ["user"]


def test_csv_skips_blank_lines(tmp_path: Path) -> None:
    path = _csv(tmp_path / "rows.csv", [["a"], ["1"], ["", ""], ["2"]])
    table = read_table(path)
    assert [row.index for row in table.rows] == [1, 2]
    assert [row.values["a"] for row in table.rows] == ["1", "2"]


def test_limit_only_takes_the_first_rows(tmp_path: Path) -> None:
    path = _csv(tmp_path / "rows.csv", [["a"], ["1"], ["2"], ["3"]])
    table = read_table(path, limit=2)
    assert [row.values["a"] for row in table.rows] == ["1", "2"]


def test_missing_file_is_reported(tmp_path: Path) -> None:
    with pytest.raises(FlowInvalid, match="数据文件不存在"):
        read_table(tmp_path / "nope.csv")


def test_unsupported_suffix_is_reported(tmp_path: Path) -> None:
    wrong = tmp_path / "rows.xls"
    wrong.write_text("a\n", encoding="utf-8")
    with pytest.raises(FlowInvalid, match="不支持的数据格式"):
        read_table(wrong)


def test_duplicate_header_is_rejected(tmp_path: Path) -> None:
    path = _csv(tmp_path / "rows.csv", [["a", "a"], ["1", "2"]])
    with pytest.raises(FlowInvalid, match="列名重复"):
        read_table(path)


def test_blank_header_in_the_middle_is_rejected(tmp_path: Path) -> None:
    """A gap in the header shifts every value after it, so it cannot slide."""
    path = _csv(tmp_path / "rows.csv", [["a", "", "c"], ["1", "2", "3"]])
    with pytest.raises(FlowInvalid, match="空列名"):
        read_table(path)


def test_trailing_blank_header_columns_are_trimmed(tmp_path: Path) -> None:
    path = _csv(tmp_path / "rows.csv", [["a", "", ""], ["1", "", ""]])
    assert read_table(path).columns == ["a"]


def test_empty_csv_is_rejected(tmp_path: Path) -> None:
    empty = tmp_path / "rows.csv"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(FlowInvalid, match="数据表为空"):
        read_table(empty)


# ------------------------------------------------------------------- columns


def test_missing_column_names_it_and_the_row(tmp_path: Path) -> None:
    path = _csv(tmp_path / "rows.csv", [["user"], ["demo"]])
    table = read_table(path)

    with pytest.raises(FlowInvalid) as info:
        check_columns(table, {"user", "order_no"})

    message = str(info.value)
    assert "order_no" in message
    assert "第 1 行" in message
    assert "user" in message  # lists what does exist


def test_check_columns_passes_when_everything_is_there(tmp_path: Path) -> None:
    path = _csv(tmp_path / "rows.csv", [["user"], ["demo"]])
    check_columns(read_table(path), {"user"})


# ---------------------------------------------------------------------- xlsx


def _xlsx(path: Path, rows: list[list[object]], *, sheet: str = "Data") -> Path:
    from openpyxl import Workbook

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet
    for row in rows:
        worksheet.append(row)
    workbook.save(path)
    return path


def test_xlsx_reads_text_numbers_and_dates(tmp_path: Path) -> None:
    from datetime import date

    path = _xlsx(
        tmp_path / "rows.xlsx",
        [
            ["user", "count", "day", "note"],
            ["demo", 12, date(2026, 11, 30), None],
        ],
    )
    table = read_table(path)

    assert table.columns == ["user", "count", "day", "note"]
    assert table.rows[0].values == {
        "user": "demo",
        "count": "12",  # 12.0 must not leak the decimal
        "day": "2026-11-30",
        "note": "",
    }


def test_xlsx_named_sheet(tmp_path: Path) -> None:
    path = _xlsx(tmp_path / "rows.xlsx", [["a"], ["1"]], sheet="订单")
    assert read_table(path, sheet="订单").rows[0].values == {"a": "1"}

    with pytest.raises(FlowInvalid, match="工作表不存在"):
        read_table(path, sheet="别的")


def test_xlsx_leading_zero_text_survives(tmp_path: Path) -> None:
    """A cell typed as text keeps its leading zeros."""
    path = _xlsx(tmp_path / "rows.xlsx", [["order_no"], ["0012"]])
    assert read_table(path).rows[0].values["order_no"] == "0012"


def test_table_len_matches_rows(tmp_path: Path) -> None:
    path = _csv(tmp_path / "rows.csv", [["a"], ["1"], ["2"]])
    assert len(read_table(path)) == 2
    assert isinstance(read_table(path), DataTable)


def test_csv_roundtrip_with_csv_module(tmp_path: Path) -> None:
    """Sanity check: the writer/reader pair agrees on quoting."""
    path = tmp_path / "rows.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["note"])
        writer.writerow(["含逗号, 的值"])
    assert read_table(path).rows[0].values["note"] == "含逗号, 的值"
