"""Ensure every exported table is written with its rows in a stable order."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from bna.lib.core import exporter

if TYPE_CHECKING:
    import pathlib

CATALOGUED_TABLES = sorted(
    {table for tables in exporter.TABLE_CATALOG.values() for table in tables}
)


@pytest.mark.parametrize("table", CATALOGUED_TABLES)
def test_catalogued_table_has_an_export_order(table: str) -> None:
    """Ensure each catalogued table is sorted on export."""
    assert exporter.EXPORT_ORDER.get(table)
    assert exporter.select_ordered(table).endswith(
        f"ORDER BY {', '.join(exporter.EXPORT_ORDER[table])}"
    )


def test_select_ordered_rejects_an_unknown_table() -> None:
    """Ensure a table without an export order is not exported unsorted."""
    with pytest.raises(ValueError, match="no export order"):
        exporter.select_ordered("neighborhood_unknown")


def test_auto_export_rejects_an_unknown_table_before_writing(
    tmp_path: pathlib.Path,
) -> None:
    """Ensure no file is written when one of the tables cannot be sorted."""
    tables = {"csv": ["mileage"], "geojson": ["neighborhood_unknown"]}
    with pytest.raises(ValueError, match="neighborhood_unknown"):
        exporter.auto_export(tmp_path, tables, "postgresql://localhost/unused")
    assert not list(tmp_path.iterdir())
