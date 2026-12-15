"""Test the ingestor."""

from __future__ import annotations

import csv
from typing import TYPE_CHECKING

import pytest
import sqlalchemy

from bna.lib.core import (
    analysis,
    ingestor,
)

if TYPE_CHECKING:
    import pathlib


@pytest.mark.parametrize(
    ("city_fips", "expected"),
    [
        pytest.param("0000000", "0000000", id="non-US city"),
        pytest.param("3570670", "3570670", id="US city"),
    ],
)
def test_retrieve_city_speed_limit_pads_the_fips_code(
    monkeypatch: pytest.MonkeyPatch,
    city_fips: str,
    expected: str,
) -> None:
    """Ensure the city FIPS code is looked up as stored in ``char(7)``."""
    queries: list[str] = []
    monkeypatch.setattr(
        ingestor,
        "retrieve_speed_limit",
        lambda _, query: queries.append(query),
    )
    ingestor.retrieve_city_speed_limit(None, city_fips)  # ty: ignore[invalid-argument-type]
    assert queries == [
        f"SELECT speed FROM city_speed WHERE fips_code_city = '{expected}';"
    ]


def test_retrieve_city_speed_limit_finds_the_prepared_non_us_speed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """Ensure the import looks up the FIPS code ``prepare`` wrote for a non-US city."""
    analysis.change_speed_limit(tmp_path, "orange", "ZZ", 25)
    with (tmp_path / "city_fips_speed.csv").open() as f:
        (row,) = csv.DictReader(f)
    queries: list[str] = []
    monkeypatch.setattr(
        ingestor,
        "retrieve_speed_limit",
        lambda _, query: queries.append(query),
    )
    ingestor.retrieve_city_speed_limit(None, "0000000")  # ty: ignore[invalid-argument-type]
    assert f"fips_code_city = '{row['fips_code_city']}'" in queries[0]


@pytest.mark.parametrize(
    ("state_fips", "city_fips", "state_speed", "city_speed", "expected"),
    [
        pytest.param(
            "04",
            "0423620",
            "25",
            None,
            ("04", "0423620", 25, None),
            id="US city with leading zeros",
        ),
        pytest.param(
            "35",
            "3570670",
            "30",
            25,
            ("35", "3570670", 30, 25),
            id="US city",
        ),
        pytest.param(
            "00",
            "0000000",
            None,
            "30",
            ("00", "0000000", None, 30),
            id="non-US city",
        ),
    ],
)
def test_save_speed_limits_keeps_the_leading_zeros(
    state_fips: str,
    city_fips: str,
    state_speed: str | None,
    city_speed: int | str | None,
    expected: tuple[str, str, int | None, int | None],
) -> None:
    """Ensure the FIPS codes are stored as given, leading zeros included.

    SQLite gives the ``char`` columns a text affinity, so an unquoted ``04`` is
    stored as ``'4'``, as PostgreSQL does.
    """
    engine = sqlalchemy.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(
            sqlalchemy.text(
                f"CREATE TABLE {ingestor.RESIDENTIAL_SPEED_LIMIT_TABLE} ("
                "state_fips_code char(2), city_fips_code char(7), "
                "state_speed smallint, city_speed smallint);"
            )
        )
    ingestor.save_speed_limits(engine, state_fips, city_fips, state_speed, city_speed)
    with engine.connect() as conn:
        rows = conn.execute(
            sqlalchemy.text(f"SELECT * FROM {ingestor.RESIDENTIAL_SPEED_LIMIT_TABLE};")
        ).all()
    assert [tuple(row) for row in rows] == [expected]
