"""Test the import sub-command."""

from __future__ import annotations

import asyncio
from typing import (
    TYPE_CHECKING,
    Any,
)

import click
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
            None,
            id="non-US city falls back on the prepared speed limit",
        ),
        pytest.param(
            ["australia", "orange", "new south wales", "--city-speed-limit", "25"],
            {
                "country": "australia",
                "city": "orange",
                "region": "new south wales",
                "city_speed_limit": 25,
            },
            25,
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
            25,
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
    expected: int | None,
) -> None:
    """Ensure ``bna import all`` and ``bna run`` store the same city speed limit."""
    imported = import_all_override(tmp_path, all_wrapper_calls, args)
    ran = run_override(monkeypatch, tmp_path, all_wrapper_calls, **kwargs)
    assert imported == ran == expected


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        pytest.param(
            ["australia", "orange", "new south wales"],
            None,
            id="without a speed limit",
        ),
        pytest.param(
            ["australia", "orange", "new south wales", "--city-speed-limit", "25"],
            25,
            id="with a speed limit",
        ),
    ],
)
def test_import_osm_passes_the_city_speed_limit(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    args: list[str],
    expected: int | None,
) -> None:
    """Ensure ``bna import osm`` passes ``--city-speed-limit`` to the ingestor."""
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(ingestor, "osm_wrapper", lambda **kwargs: calls.append(kwargs))
    result = runner.invoke(
        root.app,
        ["import", "osm", "--data-dir", str(tmp_path), *args],
        env={"DATABASE_URL": DATABASE_URL},
    )
    assert result.exit_code == 0, result.output
    assert [call["city_speed_limit_override"] for call in calls] == [expected]


@pytest.mark.parametrize("command", ["all", "osm"])
@pytest.mark.parametrize("speed", ["0", "-5"])
def test_import_rejects_a_city_speed_limit_below_one(
    tmp_path: pathlib.Path,
    all_wrapper_calls: list[dict[str, Any]],
    command: str,
    speed: str,
) -> None:
    """Ensure a speed limit that ``prepare`` would replace with 30 is refused."""
    result = runner.invoke(
        root.app,
        [
            "import",
            command,
            "--data-dir",
            str(tmp_path),
            "australia",
            "orange",
            "new south wales",
            "--city-speed-limit",
            speed,
        ],
        env={"DATABASE_URL": DATABASE_URL},
    )
    assert result.exit_code == 2, result.output
    assert not all_wrapper_calls


def test_import_all_pads_the_fips_code_of_a_non_us_city(
    tmp_path: pathlib.Path,
    all_wrapper_calls: list[dict[str, Any]],
) -> None:
    """Ensure ``0`` reaches the library as the non-US FIPS code ``0000000``."""
    result = runner.invoke(
        root.app,
        [
            "import",
            "all",
            "--data-dir",
            str(tmp_path),
            "australia",
            "orange",
            "australia",
            "0",
        ],
        env={"DATABASE_URL": DATABASE_URL},
    )
    assert result.exit_code == 0, result.output
    assert [call["fips_code"] for call in all_wrapper_calls] == ["0000000"]


@pytest.mark.parametrize(
    ("fips_code", "message"),
    [
        pytest.param(
            "3",
            "'0000003' has state FIPS prefix '00', "
            "which does not match the NM prefix '35'",
            id="1 digit",
        ),
        pytest.param(
            "35",
            "'0000035' has state FIPS prefix '00', "
            "which does not match the NM prefix '35'",
            id="state code only",
        ),
        pytest.param(
            "350000",
            "'0350000' has state FIPS prefix '03', "
            "which does not match the NM prefix '35'",
            id="6 digits",
        ),
        pytest.param(
            "12a4",
            "FIPS code must be 1 to 7 digits",
            id="letters",
        ),
        pytest.param(
            "-1",
            "FIPS code must be 1 to 7 digits",
            id="negative",
        ),
        pytest.param(
            "12345678",
            "FIPS code must be 1 to 7 digits",
            id="8 digits from another state",
        ),
        pytest.param(
            "35706700",
            "FIPS code must be 1 to 7 digits",
            id="8 digits matching the state",
        ),
        pytest.param(
            "35abcde",
            "FIPS code must be 1 to 7 digits",
            id="letters matching the state",
        ),
    ],
)
def test_import_all_rejects_an_invalid_fips_code(
    tmp_path: pathlib.Path,
    all_wrapper_calls: list[dict[str, Any]],
    fips_code: str,
    message: str,
) -> None:
    """Ensure an invalid FIPS code is refused before importing."""
    result = runner.invoke(
        root.app,
        [
            "import",
            "all",
            "--data-dir",
            str(tmp_path),
            "--",
            "usa",
            "santa rosa",
            "new mexico",
            fips_code,
        ],
        env={"DATABASE_URL": DATABASE_URL},
    )
    assert result.exit_code == 2, result.output
    assert message in " ".join(click.unstyle(result.output).replace("│", " ").split())
    assert not all_wrapper_calls


@pytest.fixture
def osm_wrapper_calls(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Record the calls to ``ingestor.osm_wrapper`` instead of importing."""
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(ingestor, "osm_wrapper", lambda **kwargs: calls.append(kwargs))
    return calls


@pytest.mark.parametrize("command", ["all", "osm"])
def test_import_resets_the_fips_code_of_a_non_us_city(
    tmp_path: pathlib.Path,
    all_wrapper_calls: list[dict[str, Any]],
    osm_wrapper_calls: list[dict[str, Any]],
    command: str,
) -> None:
    """Ensure a non-US city reaches the library as ``0000000``, whatever its code."""
    result = runner.invoke(
        root.app,
        [
            "import",
            command,
            "--data-dir",
            str(tmp_path),
            "australia",
            "orange",
            "australia",
            "1",
        ],
        env={"DATABASE_URL": DATABASE_URL},
    )
    assert result.exit_code == 0, result.output
    calls = all_wrapper_calls + osm_wrapper_calls
    assert [call["fips_code"] for call in calls] == ["0000000"]


@pytest.mark.parametrize("command", ["all", "osm"])
@pytest.mark.parametrize("fips_code", [[], ["0"]], ids=["no code", "0"])
def test_import_requires_the_fips_code_of_a_us_city(
    tmp_path: pathlib.Path,
    all_wrapper_calls: list[dict[str, Any]],
    osm_wrapper_calls: list[dict[str, Any]],
    command: str,
    fips_code: list[str],
) -> None:
    """Ensure a US city cannot be imported without its own FIPS code."""
    result = runner.invoke(
        root.app,
        [
            "import",
            command,
            "--data-dir",
            str(tmp_path),
            "usa",
            "santa rosa",
            "new mexico",
            *fips_code,
        ],
        env={"DATABASE_URL": DATABASE_URL},
    )
    assert result.exit_code == 2, result.output
    assert "a FIPS code is required for US cities" in " ".join(
        click.unstyle(result.output).replace("│", " ").split()
    )
    assert not all_wrapper_calls
    assert not osm_wrapper_calls
