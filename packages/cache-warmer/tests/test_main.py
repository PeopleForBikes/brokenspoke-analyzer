"""Test the main module."""

from __future__ import annotations

from importlib import metadata
from typing import TYPE_CHECKING

import aiohttp
import pytest
import typer
import yarl
from obstore import exceptions as obstore_exceptions
from typer.testing import CliRunner

from bna.cache_warmer import main
from bna.lib import datastore
from bna.lib.core import datasource

if TYPE_CHECKING:
    from unittest.mock import (
        AsyncMock,
        MagicMock,
    )

    from pytest_mock import MockerFixture

runner = CliRunner()


@pytest.fixture
def run_downloads(mocker: MockerFixture) -> AsyncMock:
    """Replace the downloads."""
    return mocker.patch.object(main, "_run_downloads", new=mocker.AsyncMock())


@pytest.fixture
def build_store(mocker: MockerFixture) -> MagicMock:
    """Replace the store construction, which would touch the user cache."""
    return mocker.patch.object(main, "_build_store")


def test_help_lists_the_subcommands() -> None:
    """Ensure the help advertises every cache target."""
    result = runner.invoke(main.app, ["--help"])
    assert result.exit_code == 0
    for subcommand in ["local", "s3"]:
        assert subcommand in result.output


def test_app_exposes_the_version_option() -> None:
    """Ensure the app exposes ``--version``."""
    command = typer.main.get_command(main.app)
    names = {opt for param in command.params for opt in param.opts}
    assert "--version" in names


def test_version_prints_the_distribution_version() -> None:
    """Ensure ``--version`` prints the version of ``bna-cache-warmer``."""
    result = runner.invoke(main.app, ["--version"])
    assert result.exit_code == 0, result.output
    expected = f"bna-cache-warmer version: {metadata.version('bna-cache-warmer')}"
    assert expected in result.output


@pytest.mark.parametrize(
    ("flags", "clear_osm"),
    [([], False), (["--clear-osm"], True)],
)
def test_local_warms_the_user_cache(
    run_downloads: AsyncMock,
    build_store: MagicMock,
    flags: list[str],
    *,
    clear_osm: bool,
) -> None:
    """Ensure ``local`` downloads into the user cache store."""
    result = runner.invoke(main.app, ["local", "--mirror", "https://mirror", *flags])
    assert result.exit_code == 0, result.output
    build_store.assert_called_once_with("https://mirror")
    run_downloads.assert_awaited_once_with(
        build_store.return_value,
        cache_only=True,
        clear_osm=clear_osm,
    )


def test_s3_warms_the_bucket(
    mocker: MockerFixture,
    run_downloads: AsyncMock,
    build_store: MagicMock,
) -> None:
    """Ensure ``s3`` downloads into a store whose cache is the given bucket."""
    create_s3_store = mocker.patch.object(main.exporter, "create_s3_store")
    result = runner.invoke(main.app, ["s3", "--bucket", "warm-bucket"])
    assert result.exit_code == 0, result.output
    build_store.assert_called_once_with(None)
    create_s3_store.assert_called_once_with("warm-bucket")
    store = build_store.return_value
    assert store.cache is create_s3_store.return_value
    run_downloads.assert_awaited_once_with(store, cache_only=True, clear_osm=False)


# ------------------------------------------------------------------------------
# OSM regions: every one of them is downloaded, or reported as missing.
# ------------------------------------------------------------------------------
def http_error(status: int) -> aiohttp.ClientResponseError:
    """Create the error of a server answering with an error status."""
    url = yarl.URL("https://example.com")
    request = aiohttp.RequestInfo(url, "GET", headers=None, real_url=url)  # ty:ignore[invalid-argument-type]
    return aiohttp.ClientResponseError(request, (), status=status)


@pytest.fixture
def warmed_store(mocker: MockerFixture, build_store: MagicMock) -> MagicMock:
    """Replace the store with one which downloads nothing, for three regions."""
    store = mocker.create_autospec(datastore.BNADataStore, instance=True)
    build_store.return_value = store
    mocker.patch.object(
        main, "list_osm_regions", return_value=["alabama", "delaware", "utah"]
    )
    return store


def test_osm_regions_all_resolve_to_a_url() -> None:
    """Ensure the warmer does not list a region it can never download."""
    regions = [r for r in main.list_osm_regions() if r not in main.SKIPPED_OSM_REGIONS]
    assert len(regions) == len(set(regions))
    for region in regions:
        assert datasource.OSMAdapter(region).urls


def test_skipped_osm_regions_are_all_listed() -> None:
    """Ensure no region escapes the skip list because its name is misspelled."""
    assert set(main.list_osm_regions()) >= main.SKIPPED_OSM_REGIONS


@pytest.mark.parametrize(
    ("region", "expected_path"),
    [
        ("beijing", "asia/china/beijing/beijing-latest.osm.pbf"),
        ("berlin", "europe/germany/berlin/berlin-latest.osm.pbf"),
        ("georgia", "north-america/us/georgia/georgia-latest.osm.pbf"),
    ],
)
def test_osm_regions_include_ambiguous_names(region: str, expected_path: str) -> None:
    """Ensure the regions sharing their name with another one are downloaded."""
    assert region in main.list_osm_regions()
    assert region not in main.SKIPPED_OSM_REGIONS
    assert datasource.OSMAdapter(region).urls[0].path == f"/{expected_path}"


@pytest.mark.parametrize("flags", [[], ["--clear-osm"]])
@pytest.mark.parametrize(
    "error",
    [
        http_error(503),
        aiohttp.ServerDisconnectedError(),
        TimeoutError(),
        ValueError("unknown region"),
        obstore_exceptions.GenericError("the upload failed"),
    ],
    ids=["http-status", "disconnected", "timeout", "value-error", "storage"],
)
def test_failed_osm_region_is_reported_at_the_end(
    warmed_store: MagicMock, error: Exception, flags: list[str]
) -> None:
    """Ensure a failed region fails the command, but not the next downloads."""

    async def download(_session: object, region: str, **_kwargs: object) -> None:
        if region == "delaware":
            raise error

    warmed_store.download_osm_data.side_effect = download

    result = runner.invoke(main.app, ["local", *flags])

    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit), result.exception
    assert "1 OSM region(s) missing from the cache: delaware" in result.output
    attempted = [c.args[1] for c in warmed_store.download_osm_data.await_args_list]
    assert attempted == ["alabama", "delaware", "utah"]
    assert warmed_store.clear_source.await_count == len(flags)


@pytest.mark.parametrize(
    "error",
    [
        datastore.ReadOnlyCacheError("read-only cache"),
        obstore_exceptions.PermissionDeniedError("access denied"),
        obstore_exceptions.GenericError("Read-only file system (os error 30)"),
    ],
    ids=["read-only", "permission-denied", "read-only-file-system"],
)
def test_refused_cache_access_stops_the_osm_downloads(
    warmed_store: MagicMock, error: Exception
) -> None:
    """Ensure the warmer does not try every region when none can be cached."""
    warmed_store.download_osm_data.side_effect = error

    result = runner.invoke(main.app, ["local"])

    assert result.exception is error
    warmed_store.download_osm_data.assert_awaited_once()


def test_successful_osm_downloads_exit_without_error(warmed_store: MagicMock) -> None:
    """Ensure the command succeeds when every region was downloaded."""
    result = runner.invoke(main.app, ["local", "--clear-osm"])

    assert result.exit_code == 0, result.output
    assert "missing from the cache" not in result.output
    warmed_store.clear_source.assert_awaited_once()
