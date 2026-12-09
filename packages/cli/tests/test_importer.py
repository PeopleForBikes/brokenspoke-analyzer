"""Test the import sub-command."""

from __future__ import annotations

import asyncio
from typing import (
    TYPE_CHECKING,
    Any,
)

import pytest
from typer.testing import CliRunner

from bna.cli import (
    root,
    run_with,
)
from bna.lib.core import ingestor

if TYPE_CHECKING:
    import pathlib

runner = CliRunner()

DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/postgres"


class ImportStoppedError(Exception):
    """Stop ``bna run`` once it has called the ingestor."""


@pytest.fixture
def all_wrapper_calls(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Record the calls to ``ingestor.all_wrapper`` instead of importing."""
    calls: list[dict[str, Any]] = []

    async def fake_all_wrapper(**kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(ingestor, "all_wrapper", fake_all_wrapper)
    return calls


def import_all_override(
    tmp_path: pathlib.Path,
    calls: list[dict[str, Any]],
    args: list[str],
) -> str | None:
    """Run ``bna import all`` and return the city speed limit override it passed."""
    result = runner.invoke(
        root.app,
        ["import", "all", "--data-dir", str(tmp_path), *args],
        env={"DATABASE_URL": DATABASE_URL},
    )
    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    return calls.pop()["city_speed_limit_override"]


def run_override(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    calls: list[dict[str, Any]],
    **kwargs: Any,
) -> str | None:
    """Run ``bna run`` up to the import and return the override it passed."""

    async def fake_prepare(**_: Any) -> None:
        pass

    async def stop_after_import(**import_kwargs: Any) -> None:
        calls.append(import_kwargs)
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
    assert len(calls) == 1
    return calls.pop()["city_speed_limit_override"]


@pytest.mark.parametrize(
    ("args", "kwargs", "expected"),
    [
        pytest.param(
            ["australia", "orange", "new south wales"],
            {"country": "australia", "city": "orange", "region": "new south wales"},
            "30",
            id="non-US city defaults to 30 mph",
        ),
        pytest.param(
            ["australia", "orange", "new south wales", "--city-speed-limit", "25"],
            {
                "country": "australia",
                "city": "orange",
                "region": "new south wales",
                "city_speed_limit": 25,
            },
            "25",
            id="non-US city with an explicit speed limit",
        ),
        pytest.param(
            ["usa", "santa rosa", "new mexico", "3570670"],
            {
                "country": "usa",
                "city": "santa rosa",
                "region": "new mexico",
                "fips_code": "3570670",
            },
            None,
            id="US city falls back on the speed limit data",
        ),
        pytest.param(
            ["usa", "santa rosa", "new mexico", "3570670", "--city-speed-limit", "25"],
            {
                "country": "usa",
                "city": "santa rosa",
                "region": "new mexico",
                "fips_code": "3570670",
                "city_speed_limit": 25,
            },
            "25",
            id="US city with an explicit speed limit",
        ),
    ],
)
def test_import_all_passes_the_same_city_speed_limit_as_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    all_wrapper_calls: list[dict[str, Any]],
    args: list[str],
    kwargs: dict[str, Any],
    expected: str | None,
) -> None:
    """Ensure ``bna import all`` and ``bna run`` store the same city speed limit."""
    imported = import_all_override(tmp_path, all_wrapper_calls, args)
    ran = run_override(monkeypatch, tmp_path, all_wrapper_calls, **kwargs)
    assert imported == ran == expected
