"""Test the run-with sub-command."""

from __future__ import annotations

import asyncio
from typing import (
    TYPE_CHECKING,
    Any,
)

import pytest

from bna.cli import (
    common,
    run_with,
)

if TYPE_CHECKING:
    import pathlib

DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/postgres"


class ImportStoppedError(Exception):
    """Stop the analysis once it has called the ingestor."""


def run_until_import(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    **kwargs: Any,
) -> tuple[str, str]:
    """Run ``run_`` up to the import, and return the FIPS codes it passed on.

    Returns
    -------
    tuple[str, str]
        The FIPS code given to ``prepare_``, then to ``ingestor.all_wrapper``.
    """
    codes: list[str] = []

    async def fake_prepare(**prepare_kwargs: Any) -> None:
        codes.append(prepare_kwargs["fips_code"])

    async def stop_after_import(**import_kwargs: Any) -> None:
        codes.append(import_kwargs["fips_code"])
        raise ImportStoppedError

    monkeypatch.setattr(run_with.prepare, "prepare_", fake_prepare)
    monkeypatch.setattr(
        run_with.analysis,
        "osmnx_query",
        lambda *_: (None, None, "city"),
    )
    monkeypatch.setattr(run_with.ingestor, "all_wrapper", stop_after_import)
    with pytest.raises(ImportStoppedError):
        asyncio.run(
            run_with.run_(database_url=DATABASE_URL, data_dir=tmp_path, **kwargs),
        )
    prepared, imported = codes
    return prepared, imported


def test_run_pads_the_fips_code_of_a_us_city(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a code read without its leading zero, as by bna-batch, is padded."""
    codes = run_until_import(
        monkeypatch,
        tmp_path,
        country="united states",
        city="flagstaff",
        region="arizona",
        fips_code="423620",
    )
    assert codes == ("0423620", "0423620")


def test_run_resets_the_fips_code_of_a_non_us_city(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a non-US city is analyzed with the default FIPS code."""
    codes = run_until_import(
        monkeypatch,
        tmp_path,
        country="australia",
        city="orange",
        region="australia",
        fips_code="0",
    )
    assert codes == (common.DEFAULT_CITY_FIPS_CODE, common.DEFAULT_CITY_FIPS_CODE)


def test_run_requires_the_fips_code_of_a_us_city(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a US city cannot be analyzed without its own FIPS code."""
    with pytest.raises(ValueError, match="are required for US cities"):
        run_until_import(
            monkeypatch,
            tmp_path,
            country="usa",
            city="santa rosa",
            region="new mexico",
            fips_code="0",
        )
