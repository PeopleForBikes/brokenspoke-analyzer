"""Define the run-with sub-command."""

import asyncio
import pathlib
import subprocess
from importlib import resources

import rich
import typer
from loguru import logger

from bna.cli import (
    common,
    export,
    prepare,
)
from bna.lib import (
    utils,
)
from bna.lib.core import (
    analysis,
    compute,
    exporter,
    ingestor,
)
from bna.lib.database import dbcore

app = typer.Typer()
verbose = False


@app.command()
def compose(
    country: common.Country,
    city: common.City,
    region: common.Region = None,
    fips_code: common.FIPSCode = common.DEFAULT_CITY_FIPS_CODE,
    block_population: common.BlockPopulation = common.DEFAULT_BLOCK_POPULATION,
    block_size: common.BlockSize = common.DEFAULT_BLOCK_SIZE,
    buffer: common.Buffer = common.DEFAULT_BUFFER,
    cache_dir: common.CacheDir = None,
    city_speed_limit: common.SpeedLimit = None,
    data_dir: common.DataDir = common.DEFAULT_DATA_DIR,
    export_dir: common.ExportDirOpt = common.DEFAULT_EXPORT_DIR,
    lodes_year: common.LODESYear = None,
    max_trip_distance: common.MaxTripDistance = common.DEFAULT_MAX_TRIP_DISTANCE,
    mirror: common.Mirror = None,
    retries: common.Retries = common.DEFAULT_RETRIES,
    s3_bucket: str | None = None,
    with_export: exporter.Exporter = exporter.Exporter.local,
    with_parts: common.ComputeParts = common.DEFAULT_COMPUTE_PARTS,
    worldpop_year: common.WorldPopYear = common.DEFAULT_WORLDPOP_YEAR,
    *,
    no_cache: common.NoCache = False,
    with_bundle: bool = False,
) -> pathlib.Path | None:
    """Manage Docker Compose when running the analysis."""
    database_url = "postgresql://postgres:postgres@localhost:5432/postgres"
    try:
        subprocess.run(
            ["docker", "compose", "up", "-d", "--wait"],
            check=True,
            capture_output=not verbose,
        )
        configure_compose_db(database_url)
        export_dir_: pathlib.Path | None = asyncio.run(
            run_(
                block_population=block_population,
                block_size=block_size,
                buffer=buffer,
                cache_dir=cache_dir,
                city_speed_limit=city_speed_limit,
                city=city,
                country=country,
                data_dir=data_dir,
                database_url=database_url,
                export_dir=export_dir,
                fips_code=fips_code,
                lodes_year=lodes_year,
                max_trip_distance=max_trip_distance,
                mirror=mirror,
                no_cache=no_cache,
                region=region,
                retries=retries,
                s3_bucket=s3_bucket,
                with_bundle=with_bundle,
                with_export=with_export,
                with_parts=with_parts,
                worldpop_year=worldpop_year,
            ),
        )
    finally:
        subprocess.run(
            ["docker", "compose", "rm", "-sfv"],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["docker", "volume", "rm", "-f", "brokenspoke-analyzer_postgres"],
            check=True,
            capture_output=True,
        )
    return export_dir_


def configure_compose_db(database_url: str) -> None:
    """
    Configure the Docker Compose database, then restart it to apply its settings.

    The database is new, so the settings that only take effect after a restart,
    such as ``shared_buffers``, are always pending: rather than warning about
    them, restart the database and wait until it is healthy again.

    Parameters
    ----------
    database_url : str
        The URL of the Docker Compose database.
    """
    console = rich.get_console()
    console.log("[green]Configuring the Docker database...")
    engine = dbcore.create_psycopg_engine(database_url)
    try:
        pending_restart = dbcore.configure_docker_db(engine, warn_restart=False)
    finally:
        engine.dispose()
    # `None` means the settings pending a restart are unknown: restart anyway.
    if pending_restart == []:
        return
    console.log("[green]Restarting the Docker database to apply its settings...")
    subprocess.run(
        ["docker", "compose", "restart", "postgres"],
        check=True,
        capture_output=not verbose,
    )
    subprocess.run(
        ["docker", "compose", "up", "-d", "--wait"],
        check=True,
        capture_output=not verbose,
    )


async def run_(  # noqa: C901, PLR0912, PLR0915
    *,
    city: str,
    country: str,
    database_url: str,
    block_population: int = common.DEFAULT_BLOCK_POPULATION,
    block_size: int = common.DEFAULT_BLOCK_SIZE,
    buffer: int = common.DEFAULT_BUFFER,
    cache_dir: pathlib.Path | None = None,
    city_speed_limit: int | None = None,
    data_dir: pathlib.Path = common.DEFAULT_DATA_DIR,
    export_dir: pathlib.Path = common.DEFAULT_EXPORT_DIR,
    fips_code: str = common.DEFAULT_CITY_FIPS_CODE,
    lodes_year: int | None = None,
    max_trip_distance: int = common.DEFAULT_MAX_TRIP_DISTANCE,
    mirror: common.Mirror = None,
    no_cache: common.NoCache = False,
    region: str | None = None,
    retries: int = common.DEFAULT_RETRIES,
    s3_bucket: str | None = None,
    s3_dir: pathlib.Path | None = None,
    with_bundle: bool = False,
    with_export: exporter.Exporter = exporter.Exporter.local,
    with_parts: common.ComputeParts = common.DEFAULT_COMPUTE_PARTS,
    worldpop_year: common.WorldPopYear = common.DEFAULT_WORLDPOP_YEAR,
) -> pathlib.Path | None:
    """Run an analysis."""
    # Make mypy happy.
    if not data_dir:
        raise ValueError("`data_dir` must be set")
    if not block_size:
        raise ValueError("`block_size` must be set")
    if not block_population:
        raise ValueError("`block_population` must be set")
    if not export_dir:
        raise ValueError("`export_dir` must be set")

    # Sanity checks.
    if with_export == exporter.Exporter.s3 and not s3_bucket:
        raise ValueError("the bucket name must be specified when exporting to S3")

    # Ensure US/USA cities have the right parameters.
    country = utils.normalize_country_name(country)
    if utils.is_usa(country):
        if not (region and fips_code != common.DEFAULT_CITY_FIPS_CODE):
            raise ValueError("`state` and `fips_code` are required for US cities")
    else:
        # Ensure FIPS code has the default value for non-US cities.
        fips_code = common.DEFAULT_CITY_FIPS_CODE
        # Non-US cities have no city or state speed limit data to fall back on.
        if city_speed_limit is None:
            city_speed_limit = common.DEFAULT_CITY_SPEED_LIMIT

    # Prepare the database connection.
    engine = dbcore.create_psycopg_engine(database_url)

    # Prepare the Rich output.
    console = rich.get_console()
    msg = [f"[bold bright_blue]Processing {country}"]
    if region:
        msg.append(region)
    msg.append(f"{city} ({fips_code})")
    console.log(", ".join(msg))

    # Prepare.
    logger.debug(f"{data_dir=}")
    await prepare.prepare_(
        block_population=block_population,
        block_size=block_size,
        cache_dir=cache_dir,
        city_speed_limit=city_speed_limit,
        city=city,
        country=country,
        data_dir=data_dir,
        fips_code=fips_code,
        lodes_year=lodes_year,
        mirror=mirror,
        no_cache=bool(no_cache),
        region=region,
        retries=retries,
        worldpop_year=worldpop_year,
    )

    # Import.
    console.log("[green]Importing input files into the database...")
    with console.status("Importing..."):
        _, _, slug = analysis.osmnx_query(country, city, region)
        input_dir = data_dir / slug
        await ingestor.all_wrapper(
            city=city,
            country=country,
            data_dir=input_dir,
            database_url=database_url,
            fips_code=fips_code,
            lodes_year=lodes_year,
            region=region or country,
            city_speed_limit_override=(
                str(city_speed_limit) if city_speed_limit is not None else None
            ),
        )

    # Compute.
    console.log("[green]Computing the data...")
    traversable = resources.files("bna.lib.scripts.sql")
    res = pathlib.Path(traversable._paths[0])  # # ty:ignore[missing-attribute]
    sql_script_dir = res.resolve(strict=True)  # noqa: ASYNC240
    boundary_file = input_dir / f"{slug}.shp"
    output_srid = utils.get_srid(boundary_file.resolve(strict=True))
    state_default_speed, city_default_speed = ingestor.retrieve_default_speed_limits(
        engine,
    )
    logger.debug(f"{state_default_speed=}")
    logger.debug(f"{city_default_speed=}")
    country = utils.normalize_country_name(country)

    # Only some US states have job data.
    _, _, import_jobs = analysis.derive_state_info(region)
    logger.debug(f"{import_jobs=}")

    with console.status("[green]Computing..."):
        compute.parts(
            buffer=buffer,
            city_default_speed=city_default_speed,
            compute_parts=with_parts,
            database_url=database_url,
            import_jobs=import_jobs,
            max_trip_distance=max_trip_distance,
            output_srid=output_srid,
            sql_script_dir=sql_script_dir,
            state_default_speed=state_default_speed,
        )

    # Export.
    console.log("[green]Exporting the results...")
    if with_export == exporter.Exporter.none:
        return None
    if with_export == exporter.Exporter.local:
        export_dir = export.local(
            city=city,
            country=country,
            database_url=database_url,
            export_dir=export_dir,
            region=region,
            with_bundle=with_bundle,
        )
    elif with_export == exporter.Exporter.s3:
        if not s3_bucket:
            raise ValueError(
                "`s3_bucket` must be specified when using custom S3 export",
            )
        export_dir = await export.s3_(
            bucket_name=s3_bucket,
            city=city,
            country=country,
            database_url=database_url,
            region=region,
            with_bundle=with_bundle,
        )
    elif with_export == exporter.Exporter.s3_custom:
        if not s3_bucket:
            raise ValueError(
                "`s3_bucket` must be specified when using custom S3 export",
            )
        if not s3_dir:
            raise ValueError("`s3_dir` must be specified when using custom S3 export")
        export_dir = await export.s3_custom_(
            bucket_name=s3_bucket,
            database_url=database_url,
            s3_dir=s3_dir,
            with_bundle=with_bundle,
        )
    elif with_export == exporter.Exporter.r2:
        if not s3_bucket:
            raise ValueError(
                "`s3_bucket` must be specified when using custom R2 export",
            )
        export_dir = await export.r2_(
            database_url=database_url,
            bucket_name=s3_bucket,
            country=country,
            city=city,
            region=region,
            with_bundle=with_bundle,
        )
    elif with_export == exporter.Exporter.r2_custom:
        if not s3_bucket:
            raise ValueError(
                "`s3_bucket` must be specified when using custom R2 export",
            )
        if not s3_dir:
            raise ValueError("`s3_dir` must be specified when using custom R2 export")
        export_dir = await export.r2_custom_(
            database_url=database_url,
            bucket_name=s3_bucket,
            r2_dir=s3_dir,
            with_bundle=with_bundle,
        )
    return export_dir
