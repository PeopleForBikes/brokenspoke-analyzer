"""
Pre-populate the analyzer cache.

This is a small utility to warm-up you cache with US data.

The cache will be populated with the following items:
    - US 2020 Census blocks
    - US 2022 LODES data (employment)
    - US 2025 Census Places
    - US 2025 Census County Subdivisions
    - US Water blocks
    - US State speed limits
    - US City speed limits
    - OSM data for countries we process

From the root of this repository run:
```bash
uv run bna-cache-warmer --help
```
"""

from __future__ import annotations

import asyncio
import os
import pathlib
from itertools import chain
from typing import Annotated

import aiohttp
import pycountry
import rich
import typer
from obstore import exceptions as obstore_exceptions
from pyrosm import data

from bna.cli import (
    common,
    root,
)
from bna.lib import (
    datastore,
    file_utils,
)
from bna.lib.core import (
    datasource,
    downloader,
    exporter,
)

# Ensure DC is considered a US state.
# https://github.com/unitedstates/python-us/issues/67
os.environ["DC_STATEHOOD"] = "1"
import us

ClearOsm = Annotated[bool, typer.Option(help="Delete OSM data before upload.")]

# Regions with known issues, ambiguities or overlap.
SKIPPED_OSM_REGIONS = frozenset(
    {
        "canada",
        "costa-rica",
        "east-timor",
        "el-salvador",
        "france",
        "germany",
        "ile-de-clipperton",
        "pitcairn-islands",
        "polynesie-francaise",
        "russia",
        "us_midwest",
        "us_northeast",
        "us_pacific",
        "us_south",
        "us_west",
        "usa",
        "wallis-et-futuna",
    }
)

app = typer.Typer(no_args_is_help=True)


@app.callback()
def callback(
    version: Annotated[
        bool | None,
        typer.Option(
            "--version",
            help="Show the application's version and exit.",
            callback=common.version_callback("bna-cache-warmer"),
            is_eager=True,
        ),
    ] = None,
) -> None:
    """Pre-populate the analyzer cache, locally or in S3."""


def list_osm_regions() -> list[str]:
    """
    List the OSM regions known to `pyrosm`, without duplicates.

    Some are not downloaded: see `SKIPPED_OSM_REGIONS`.

    Returns:
        The names of the regions, as given to the analyzer.

    Example:
        >>> "delaware" in list_osm_regions()
        True
    """
    regions = chain.from_iterable(data.available["regions"].values())  # ty:ignore[missing-union-attribute]
    subregions = chain.from_iterable(data.available["subregions"].values())  # ty:ignore[missing-union-attribute]
    return list(dict.fromkeys(chain(regions, map(str.lower, subregions))))


async def download_osm_regions(
    bna_store: datastore.BNADataStore,
    session: aiohttp.ClientSession,
    *,
    cache_only: bool = True,
) -> list[str]:
    """
    Download every OSM region, going on with the next one when one fails.

    Parameters:
        bna_store: the store to download the regions into.
        session: the HTTP session used for downloads.
        cache_only: only fill the cache, and leave the data store as it is.

    Returns:
        The names of the regions which could not be downloaded or cached.

    Raises:
        ReadOnlyCacheError: if the cache refuses a write for lack of permission.
        obstore.exceptions.BaseError: if the cache refuses any other access for
            lack of permission.
    """
    console = rich.get_console()
    osm_regions = list_osm_regions()
    failed_regions: list[str] = []
    for i, region in enumerate(osm_regions):
        with console.status(
            f"[{i + 1}/{len(osm_regions)}] Processing OSM {region}",
        ):
            console.log(f"Downloading OSM data for {region}")

            # Skip regions with known issues, ambiguities or overlap.
            if region in SKIPPED_OSM_REGIONS:
                console.log(f"Skipping {region} due to ambiguity/issues/overlap")
                continue

            # Fetch the region file.
            try:
                await bna_store.download_osm_data(
                    session,
                    region,
                    cache_only=cache_only,
                )
            except asyncio.TimeoutError as e:  # noqa: UP041
                console.log(f"Timeout downloading OSM data for {region}: {e}")
                failed_regions.append(region)
            except (ValueError, aiohttp.ClientError) as e:
                console.log(f"Error downloading OSM data for {region}: {e}")
                failed_regions.append(region)
            except obstore_exceptions.BaseError as e:
                # Without access to the cache, the other regions fail as well.
                if datastore.is_permission_error(e):
                    raise
                console.log(f"Error caching OSM data for {region}: {e}")
                failed_regions.append(region)
    return failed_regions


async def _run_downloads(
    bna_store: datastore.BNADataStore,
    *,
    cache_only: bool = True,
    clear_osm: bool = False,
) -> None:
    """
    Run the download pipeline using the provided BNADataStore.

    An OSM region which cannot be downloaded does not stop the others.

    Raises:
        typer.Exit: with the code 1, once everything else was downloaded, if
            some OSM regions are missing from the cache.
    """
    console = rich.get_console()

    async with downloader.create_session() as session:
        console.log("Downloading state speed limits")
        await bna_store.download_state_speed_limits(session, cache_only=cache_only)
        console.log("Downloading city speed limits")
        await bna_store.download_city_speed_limits(session, cache_only=cache_only)

        # Download US Census data.
        for i, (fips, abbr) in enumerate(us.states.mapping("fips", "abbr").items()):
            if fips in {"60", "66", "69", "72", "78"}:
                continue
            with console.status(
                f"[{i + 1}/{len(us.states.STATES)}] Processing {abbr} ({fips})",
            ):
                console.log(f"Downloading US Census data for {abbr} ({fips})")
                await bna_store.download_2020_census_blocks(
                    session, fips, cache_only=cache_only
                )
                console.log(f"Downloading LODES data for {abbr} ({fips})")
                await bna_store.download_lodes_data(
                    session,
                    abbr,
                    cache_only=cache_only,
                )
                console.log(f"Downloading US Census Place for {abbr} ({fips})")
                place = datasource.PlaceAdapter(2025, fips)
                await bna_store.fetch_from_source(session, place, cache_only=cache_only)
                console.log(
                    f"Downloading US Census County Subdivisions for {abbr} ({fips})"
                )
                cousub = datasource.CountySubdivisionAdapter(2025, fips)
                await bna_store.fetch_from_source(
                    session, cousub, cache_only=cache_only
                )

        # Download Worldpop data.
        for i, country in enumerate(pycountry.countries):
            with console.status(
                f"[{i + 1}/{len(pycountry.countries)}] "
                f"Downloading Worldpop data for {country.name}"
            ):
                console.log(f"Downloading Worldpop data for {country.name}")
                try:
                    await bna_store.download_worldpop(
                        session,
                        country.alpha_3,
                        2026,
                        # Unused: prepare() only runs when cache_only=False
                        pathlib.Path(),
                        cache_only=cache_only,
                    )
                except aiohttp.ClientResponseError as e:
                    console.log(
                        f"Skipping Worldpop data for {country.name}: {e.message}"
                    )

        # Download OSM data.
        if clear_osm:
            console.log("Deleting existing OSM data from cache")
            await bna_store.clear_source(
                datasource.OSMAdapter("all"), cache_only=cache_only
            )

        failed_regions = await download_osm_regions(
            bna_store, session, cache_only=cache_only
        )

    # The cache is incomplete, all the more so when it was cleared first.
    if failed_regions:
        console.print(
            f"{len(failed_regions)} OSM region(s) missing from the cache: "
            f"{', '.join(failed_regions)}"
        )
        raise typer.Exit(code=1)


def _build_store(mirror: str | None) -> datastore.BNADataStore:
    return datastore.BNADataStore(
        pathlib.Path(file_utils.get_user_cache_dir()),
        datastore.CacheType.USER_CACHE,
        mirror=mirror,
    )


def _build_s3_store(bucket: str, mirror: str | None) -> datastore.BNADataStore:
    store = _build_store(mirror)
    store.cache = exporter.create_s3_store(bucket)
    return store


@app.command("local")
def local(
    mirror: common.Mirror = None,
    *,
    clear_osm: ClearOsm = False,
) -> None:
    """Warm the local user cache using the existing cache-warmer pipeline."""
    root._verbose_callback(0)
    bna_store = _build_store(mirror)
    asyncio.run(_run_downloads(bna_store, cache_only=True, clear_osm=clear_osm))


@app.command("s3")
def s3(
    bucket: Annotated[str, typer.Option(help="Target S3 bucket name.")],
    mirror: common.Mirror = None,
    *,
    clear_osm: ClearOsm = False,
) -> None:
    """Warm an S3 bucket directly from upstream artifact sources."""
    root._verbose_callback(0)
    bna_store = _build_s3_store(bucket, mirror)
    asyncio.run(_run_downloads(bna_store, cache_only=True, clear_osm=clear_osm))


def main() -> None:
    """Run the default cache-warmer behavior for backwards compatibility."""
    root._verbose_callback(0)
    bna_store = _build_store(mirror=None)
    asyncio.run(_run_downloads(bna_store, cache_only=True))


if __name__ == "__main__":
    app()
