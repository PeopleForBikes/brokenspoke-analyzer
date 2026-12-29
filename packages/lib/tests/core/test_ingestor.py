"""Test the ingestor."""

from __future__ import annotations

import csv
from typing import TYPE_CHECKING

import pytest
import sqlalchemy

from bna.lib.core import (
    analysis,
    downloader,
    ingestor,
)

if TYPE_CHECKING:
    import pathlib


def prepare_lodes_files(input_dir: pathlib.Path, *names: str) -> None:
    """Create empty job files, as ``bna prepare`` names them."""
    for name in names:
        (input_dir / name).touch()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("lodes_year", "expected"),
    [
        pytest.param(None, 2022, id="latest complete year"),
        pytest.param(2021, 2021, id="explicit year"),
    ],
)
async def test_import_jobs_reads_the_year_from_the_prepared_files(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    lodes_year: int | None,
    expected: int,
) -> None:
    """Ensure the job data is imported without looking its year up online."""
    prepare_lodes_files(
        tmp_path,
        "nm_od_main_JT00_2021.csv",
        "nm_od_aux_JT00_2021.csv",
        "nm_od_main_JT00_2022.csv",
        "nm_od_aux_JT00_2022.csv",
        # Neither an incomplete year, an archive nor another state counts.
        "nm_od_main_JT00_2023.csv",
        "nm_od_aux_JT00_2023.csv.gz",
        "tx_od_main_JT00_2024.csv",
        "tx_od_aux_JT00_2024.csv",
    )

    def refuse_session() -> None:
        pytest.fail("the import must not access the network")

    monkeypatch.setattr(downloader, "create_session", refuse_session)
    loaded: list[str] = []
    monkeypatch.setattr(
        ingestor,
        "load_jobs",
        lambda _engine, _part, csvfile: loaded.append(csvfile.name),
    )
    await ingestor.import_jobs(None, "NM", lodes_year, tmp_path)  # ty: ignore[invalid-argument-type]
    assert loaded == [
        f"nm_od_main_JT00_{expected}.csv",
        f"nm_od_aux_JT00_{expected}.csv",
    ]


def test_latest_prepared_lodes_year_needs_a_complete_year(
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a missing part is reported with the way to fix it."""
    prepare_lodes_files(tmp_path, "nm_od_main_JT00_2022.csv")
    with pytest.raises(FileNotFoundError, match="run `bna prepare` first"):
        ingestor.latest_prepared_lodes_year(tmp_path, "nm")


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
    with (tmp_path / "city_fips_speed.csv").open(newline="", encoding="utf-8-sig") as f:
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
