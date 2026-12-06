"""Ensure every exported table is written with its rows in a stable order."""

import pytest

from bna.lib.core import exporter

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
