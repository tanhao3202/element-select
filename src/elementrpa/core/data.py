"""Tabular data for data-driven runs (DESIGN.md §16.8).

A table is just "header row → one variable per column, one run per data row".
Both readers return text: an order number ``0012`` must stay ``0012``, and a
date must not become a float because the spreadsheet formatted it that way.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from elementrpa.core.errors import FlowInvalid


@dataclass
class DataRow:
    """One data row: 1-based index (header excluded) plus its values."""

    index: int
    values: dict[str, str] = field(default_factory=dict)


@dataclass
class DataTable:
    """A header plus its rows, ready to feed a flow run."""

    columns: list[str]
    rows: list[DataRow]
    source: str = ""

    def __len__(self) -> int:
        return len(self.rows)


def cell_text(value: Any) -> str:
    """Render a spreadsheet cell as text without inventing decimals.

    Args:
        value: Raw cell value from ``csv`` or ``openpyxl``.

    Returns:
        ``""`` for empty cells; integers without ``.0``; dates as ISO strings.
    """
    if value is None:
        return ""
    if isinstance(value, datetime):
        return (
            value.date().isoformat()
            if value.time() == datetime.min.time()
            else value.isoformat(timespec="seconds")
        )
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read_table(
    path: str | Path, *, sheet: str | None = None, limit: int | None = None
) -> DataTable:
    """Read a ``.csv`` or ``.xlsx`` file into a :class:`DataTable`.

    Args:
        path: File path; the suffix decides the reader.
        sheet: Worksheet name for xlsx (defaults to the active sheet).
        limit: Only take the first ``limit`` data rows (debugging aid).

    Returns:
        The parsed table.

    Raises:
        FlowInvalid: Missing file, unsupported suffix, empty table, blank or
            duplicated header names.
    """
    source = Path(path)
    if not source.is_file():
        raise FlowInvalid(f"数据文件不存在：{source}")
    suffix = source.suffix.lower()
    if suffix == ".csv":
        table = _read_csv(source)
    elif suffix in (".xlsx", ".xlsm"):
        table = _read_xlsx(source, sheet=sheet)
    else:
        raise FlowInvalid(
            f"不支持的数据格式：{source.suffix or '（无后缀）'}\n"
            "  → 支持 .csv / .xlsx（.xls 请另存为 .xlsx）"
        )
    if limit is not None:
        if limit < 1:
            raise FlowInvalid(f"--limit 必须是正整数，收到 {limit}")
        table.rows = table.rows[:limit]
    return table


def check_columns(table: DataTable, needed: set[str]) -> None:
    """Fail before the first row runs when a required variable has no column.

    Args:
        table: Parsed data.
        needed: Variable names the flow references as ``{{vars.x}}``.

    Raises:
        FlowInvalid: A required column is absent; the message names the column,
            the row that would have failed, and the columns that do exist.
    """
    missing = sorted(needed - set(table.columns))
    if not missing:
        return
    available = ", ".join(table.columns) or "（空）"
    row = table.rows[0].index if table.rows else 1
    raise FlowInvalid(
        f"数据缺少列：{', '.join(missing)}（第 {row} 行就会用到）\n"
        f"  表头：{available}\n"
        "  → 补上列，或把这些变量写进流程 vars 作为默认值"
    )


# --------------------------------------------------------------------- readers


def _read_csv(path: Path) -> DataTable:
    """Read a CSV file, tolerating the BOM Excel writes."""
    text = path.read_text(encoding="utf-8-sig")
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        raise FlowInvalid(f"数据表为空：{path}")
    columns = _columns(rows[0], path)
    body = [row for row in rows[1:] if any(cell.strip() for cell in row)]
    return DataTable(
        columns=columns,
        rows=[
            DataRow(index=index, values=_zip(columns, row))
            for index, row in enumerate(body, start=1)
        ],
        source=str(path),
    )


def _read_xlsx(path: Path, *, sheet: str | None) -> DataTable:
    """Read one worksheet with openpyxl (read-only, values only)."""
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise FlowInvalid(
            "读取 xlsx 需要 openpyxl\n  → uv add openpyxl"
        ) from exc

    workbook = load_workbook(filename=str(path), read_only=True, data_only=True)
    try:
        if sheet is not None:
            if sheet not in workbook.sheetnames:
                names = ", ".join(workbook.sheetnames) or "（无）"
                raise FlowInvalid(f"工作表不存在：{sheet!r}（现有：{names}）")
            worksheet = workbook[sheet]
        else:
            worksheet = workbook.active
        rows = [
            [cell_text(cell) for cell in row]
            for row in worksheet.iter_rows(values_only=True)
        ]
    finally:
        workbook.close()

    if not rows:
        raise FlowInvalid(f"数据表为空：{path}")
    columns = _columns(rows[0], path)
    body = [row for row in rows[1:] if any(str(cell).strip() for cell in row)]
    return DataTable(
        columns=columns,
        rows=[
            DataRow(index=index, values=_zip(columns, row))
            for index, row in enumerate(body, start=1)
        ],
        source=str(path),
    )


def _columns(header: list[Any], path: Path) -> list[str]:
    """Normalise a header row: strip, drop trailing blanks, reject duplicates."""
    names = [cell_text(cell) for cell in header]
    while names and not names[-1]:
        names.pop()
    if not names:
        raise FlowInvalid(f"数据表没有表头：{path}")
    seen: set[str] = set()
    for name in names:
        if not name:
            raise FlowInvalid(
                f"表头有空列名：{path}\n  表头：{', '.join(names)}\n"
                "  → 空列会让行值错位，请补齐或删掉该列"
            )
        if name in seen:
            raise FlowInvalid(f"表头列名重复：{name!r}")
        seen.add(name)
    return names


def _zip(columns: list[str], row: list[Any]) -> dict[str, str]:
    """Pair columns with a (possibly shorter) data row, padding with ``""``."""
    padded = list(row) + [""] * max(0, len(columns) - len(row))
    return {name: cell_text(value) for name, value in zip(columns, padded, strict=False)}
