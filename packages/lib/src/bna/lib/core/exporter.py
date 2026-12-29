"""
Define functions to export the data to various destinations.

To export the data to an object store we use the `obstore` library, which
provides a unified interface to interact with various object stores, including
S3 and R2.

The `export_store` function is the main entry point for exporting the data to an
object store. It takes care of exporting the data to a local temporary directory
and then uploading it to the destination store.

However, since `obstore` does not have the concept of folders, we cannot
create directories. For this use case, we leverage the native `boto3` library.
Same goes for listing the objects, as `obstore` cannot differentiate between
files and directories.

References:
- <https://github.com/developmentseed/obstore/issues/101>
- <https://github.com/developmentseed/obstore/issues/644>
"""

from __future__ import annotations

import datetime
import enum
import os
import pathlib
import shutil
import tempfile
import typing
from typing import TYPE_CHECKING

lazy import boto3
lazy import yarl
lazy from loguru import logger
lazy from obstore.store import from_url

lazy from bna.lib.core import runner
lazy from bna.lib.database import dbcore

if TYPE_CHECKING:
    from obstore.store import ObjectStore
    from sqlalchemy.engine import Engine

# Catalog the tables and associate them to an export format.
TABLE_CATALOG = {
    "shp": [
        "neighborhood_census_blocks",
        "neighborhood_ways",
    ],
    "geojson": [
        "neighborhood_boundary",
        "neighborhood_census_blocks",
        "neighborhood_colleges",
        "neighborhood_community_centers",
        "neighborhood_dentists",
        "neighborhood_doctors",
        "neighborhood_hospitals",
        "neighborhood_parks",
        "neighborhood_pharmacies",
        "neighborhood_retail",
        "neighborhood_schools",
        "neighborhood_social_services",
        "neighborhood_supermarkets",
        "neighborhood_transit",
        "neighborhood_universities",
        "neighborhood_ways",
        "neighborhood_ways_intersections",
    ],
    "csv": [
        "neighborhood_connected_census_blocks",
        "neighborhood_overall_scores",
        "neighborhood_score_inputs",
        "residential_speed_limit",
        "mileage",
    ],
}

# Sort the rows of every exported table, so that two runs on the same inputs
# export byte-identical files: without an ORDER BY, PostgreSQL returns the rows
# in whatever order its plan produces, which can change from one run to the
# next. Each table is sorted by its primary key, or by its natural key when it
# has none.
EXPORT_ORDER: dict[str, tuple[str, ...]] = {
    "mileage": ("feature_type",),
    "neighborhood_boundary": ("gid",),
    "neighborhood_census_blocks": ("gid",),
    "neighborhood_colleges": ("id",),
    "neighborhood_community_centers": ("id",),
    "neighborhood_connected_census_blocks": ("source_blockid20", "target_blockid20"),
    "neighborhood_dentists": ("id",),
    "neighborhood_doctors": ("id",),
    "neighborhood_hospitals": ("id",),
    "neighborhood_overall_scores": ("id",),
    "neighborhood_parks": ("id",),
    "neighborhood_pharmacies": ("id",),
    "neighborhood_retail": ("id",),
    "neighborhood_schools": ("id",),
    "neighborhood_score_inputs": ("id",),
    "neighborhood_social_services": ("id",),
    "neighborhood_supermarkets": ("id",),
    "neighborhood_transit": ("id",),
    "neighborhood_universities": ("id",),
    "neighborhood_ways": ("road_id",),
    "neighborhood_ways_intersections": ("int_id",),
    "residential_speed_limit": ("state_fips_code", "city_fips_code"),
}


class Exporter(enum.StrEnum):
    """Define the available exporters."""

    none = "none"
    local = "local"
    s3 = "s3"
    s3_custom = "s3_custom"
    r2 = "r2"
    r2_custom = "r2_custom"


def select_ordered(table: str) -> str:
    """
    Build the query that exports a table with its rows in a stable order.

    Parameters:
        table: name of a table listed in `EXPORT_ORDER`.

    Returns:
        A `SELECT` of every column of the table, sorted by its key.

    Raises:
        ValueError: the table has no entry in `EXPORT_ORDER`.

    Examples:
        >>> select_ordered("neighborhood_ways")
        'SELECT * FROM neighborhood_ways ORDER BY road_id'
        >>> select_ordered("residential_speed_limit").split(" ORDER BY ")[1]
        'state_fips_code, city_fips_code'
    """
    if table not in EXPORT_ORDER:
        raise ValueError(f"no export order defined for table {table!r}")
    return f"SELECT * FROM {table} ORDER BY {', '.join(EXPORT_ORDER[table])}"


def export_to_csv(
    export_dir: pathlib.Path,
    tables: typing.Sequence[str],
    engine: Engine,
) -> None:
    """Export a list of PostgreSQL tables to CSV files."""
    for table in tables:
        # Skip export if the table does not exist.
        if not dbcore.table_exists(engine, table):
            continue
        csv_file = export_dir / f"{table}.csv"
        dbcore.export_to_csv(engine, csv_file, select_ordered(table))


def export_to_geojson(
    export_dir: pathlib.Path,
    tables: typing.Sequence[str],
    database_url: str,
) -> None:
    """Export a list of PostGIS tables to GeoJSON files."""
    engine = dbcore.create_psycopg_engine(database_url)
    for table in tables:
        # Skip export if the table does not exist.
        if not dbcore.table_exists(engine, table):
            continue
        geojson_file = export_dir / f"{table}.geojson"
        runner.run_ogr2ogr_geojson_export(
            database_url, geojson_file, select_ordered(table)
        )


def export_to_shp(
    export_dir: pathlib.Path,
    tables: typing.Sequence[str],
    database_url: str,
) -> None:
    """Export a list of PostGIS tables to Shapefiles."""
    engine = dbcore.create_psycopg_engine(database_url)
    for table in tables:
        # Skip export if the table does not exist.
        if not dbcore.table_exists(engine, table):
            continue
        shapefile = export_dir / f"{table}.shp"
        runner.run_pgsql2shp(database_url, shapefile, table, select_ordered(table))


def auto_export(
    export_dir: pathlib.Path,
    tables: typing.Mapping[str, typing.Sequence[str]],
    database_url: str,
) -> None:
    """
    Export PostgreSQL/PostGIS tables to their respective files.

    Regular tables are exported into CSV files. GIS tables are exported either
    to geojson or sometimes shapefiles (or both). Every table is checked before
    anything is written, so that no export is left half-done.

    Raises:
        ValueError: a table has no entry in `EXPORT_ORDER`.
    """
    # Check every table first: failing on one in the middle of the export would
    # leave the files of the tables before it behind.
    unordered = sorted(
        {table for targets in tables.values() for table in targets}
        - EXPORT_ORDER.keys()
    )
    if unordered:
        raise ValueError(f"no export order defined for tables {unordered}")

    # Prepare the database connection.
    engine = dbcore.create_psycopg_engine(database_url)

    # Export the tables per target.
    export_to_shp(export_dir, tables.get("shp", []), database_url)
    export_to_geojson(export_dir, tables.get("geojson", []), database_url)
    export_to_csv(export_dir, tables.get("csv", []), engine)


def create_calver_directories(
    country: str,
    city: str,
    region: str | None,
    date_override: str | None = None,
    base_dir: pathlib.Path = pathlib.Path(),
) -> pathlib.Path:
    """
    Create a directory structure following calver to export the tables.

    The calver scheme is based and inspired by the BNA mechanics standards:
    <country>/<egion>/<city>/YY.MM[.Micro]
    See https://calver.org/#scheme for more details.

    * usa/tx/austin/23.08
    * usa/tx/austin/23.12.2
    * spain/valencia/valencia/23.08

    Examples:
        >>> today = datetime.datetime.now(tz=datetime.UTC).date()
        >>> calver = f"{today.strftime('%y.%m')}"
        >>> directory = create_calver_directories("usa", "austin", "tx")
        >>> assert directory == pathlib.Path(f"usa/tx/austin/{calver}")
    """
    p = calver_base(country, city, region, date_override, base_dir)

    # List all the directories with the same calver stem.
    dirs = list(p.parent.glob(f"{p.name}*"))

    # If there is none, it means it is the first one.
    if not dirs:
        return p

    revision = calver_revision(dirs)
    return pathlib.Path(f"{p}.{revision}")


def calver_base(
    country: str,
    city: str,
    region: str | None = None,
    date_override: str | None = None,
    base_dir: pathlib.Path = pathlib.Path(),
) -> pathlib.Path:
    """
    Build the base part of the calver path.

    Examples:
        >>> today = datetime.datetime.now(tz=datetime.UTC).date()
        >>> calver = f"{today.strftime('%y.%m')}"
        >>> directory = calver_base("usa", "austin", "tx")
        >>> assert directory == pathlib.Path(f"usa/tx/austin/{calver}")
    """
    # Start with the base path.
    p = base_dir

    # Add the country.
    p /= country.lower()

    # Add the region, falling back to the country name.
    if region:
        p /= region.lower()
    else:
        p /= country.lower()

    # Add the city.
    p /= city.lower()

    # Use the date override if any.
    if date_override:
        return p / date_override

    # Otherwise use the appropriate calver.
    today = datetime.datetime.now(tz=datetime.UTC).date()
    p /= f"{today.strftime('%y.%m')}"

    return p


def calver_revision(dirs: typing.Sequence[pathlib.Path]) -> int:
    """
    Build the revision part of the calver path.

    Examples:
        >>> dirs=[pathlib.Path('usa/new mexico/santa rosa/23.08')]
        >>> calver_revision(dirs)
        1
        >>> dirs.append(pathlib.Path('usa/new mexico/santa rosa/23.08.1'))
        >>> calver_revision(dirs)
        2
        >>> dirs.append(pathlib.Path('usa/new mexico/santa rosa/23.08.15'))
        >>> calver_revision(dirs)
        16
        >>> dirs.append(pathlib.Path('usa/new mexico/santa rosa/23.08.150'))
        >>> calver_revision(dirs)
        151
    """
    # Collect the directories with the suffixes.
    suffix_count = 2
    with_micro = [
        int(d.suffixes[-1].replace(".", ""))
        for d in dirs
        if len(d.suffixes) == suffix_count
    ]

    # If there is no directory with a micro part, create the first one.
    if not with_micro:
        return 1

    # Otherwise get the highest micro and increment it.
    return max(with_micro) + 1


def bundle(src_dir: pathlib.Path) -> pathlib.Path:
    """Bundle the content of `src_dir` into a zip file and save it into `src_dir`."""
    bundle_file = pathlib.Path("bundle.zip")
    dest = src_dir / bundle_file
    shutil.make_archive(bundle_file.stem, bundle_file.suffix[1:], src_dir)
    shutil.move(bundle_file, dest)
    return dest


def local_files(
    database_url: str,
    export_dir: pathlib.Path,
    *,
    with_bundle: bool = False,
) -> None:
    """Export result files into a local directory."""
    # Prepare the output directory.
    export_dir.mkdir(parents=True, exist_ok=True)

    # Export the catalogued tables to their associated format.
    auto_export(export_dir.resolve(strict=True), TABLE_CATALOG, database_url)

    # Bundle the result files into a zip file if needed.
    if with_bundle:
        bundle(export_dir)


def get_s3_bucket(bucket_name: str) -> typing.Any:
    """
    Get the S3 bucket.

    Authentication is done via AWS environment variables:
    - AWS_ACCESS_KEY_ID
    - AWS_SECRET_ACCESS_KEY
    - AWS_REGION
    - AWS_SESSION_TOKEN (optional)
    """
    # Initialize the S3 client.
    s3 = boto3.resource(service_name="s3")
    return s3.Bucket(bucket_name)


def get_r2_bucket(bucket_name: str) -> typing.Any:
    """
    Get the R2 bucket.

    Authentication is done via R2 environment variables:
    - CLOUDFLARE_ACCOUNT_ID
    - R2_ACCESS_KEY_ID
    - R2_SECRET_ACCESS_KEY
    """
    r2_account_id = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    r2_access_key_id = os.environ["R2_ACCESS_KEY_ID"]
    r2_secret_access_key = os.environ["R2_SECRET_ACCESS_KEY"]
    s3 = boto3.resource(
        service_name="s3",
        endpoint_url=f"https://{r2_account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=r2_access_key_id,
        aws_secret_access_key=r2_secret_access_key,
        region_name="auto",
    )
    return s3.Bucket(bucket_name)


def calver_directory_s3(
    bucket: typing.Any,
    country: str,
    city: str,
    region: str | None = None,
) -> pathlib.Path:
    """Create the calver directory in the S3 bucket."""
    # Create the calver directory.
    s3_dir = calver_base(country, city, region)

    # Check for any existing match.
    matches = [
        pathlib.Path(obj.key)
        for obj in bucket.objects.filter(Prefix=str(s3_dir))
        if str(s3_dir) in obj.key and obj.key.endswith("/")
    ]

    # In case there is already a calver folder, we must increment the revision.
    if matches:
        rev = calver_revision(matches)
        s3_dir = pathlib.Path(f"{s3_dir}.{rev}/")

    # Return the calver folder.
    return s3_dir


def mkdir_calver_directory_s3(
    bucket: typing.Any,
    country: str,
    city: str,
    region: str | None = None,
) -> pathlib.Path:
    """Create the calver directory in the S3 bucket."""
    # Create the calver directory.
    s3_dir = calver_directory_s3(bucket, country, city, region)

    # Create the folder in the bucket.
    return mkdir_s3(bucket, s3_dir)


def mkdir_s3(bucket: typing.Any, s3_dir: pathlib.Path = pathlib.Path()) -> pathlib.Path:
    """Create a custom directory in the S3 bucket."""
    bucket.put_object(Body="", Key=str(s3_dir).rstrip("/") + "/")
    return s3_dir


# ------------------------------------------------------------------------------
# Below we are using `obstore` to implement store functions.
def create_s3_store(
    bucket_name: str,
    prefix: pathlib.Path | None = None,
) -> ObjectStore:
    """
    Create the S3 store.

    Authentication is done via AWS environment variables:
    - AWS_ACCESS_KEY_ID
    - AWS_SECRET_ACCESS_KEY
    - AWS_REGION
    - AWS_SESSION_TOKEN (optional)
    """
    url = yarl.URL(f"s3://{bucket_name}")
    if prefix:
        url /= str(prefix)
    logger.debug(f"Creating S3 store with URL: {url}")
    client_options = {"timeout": "1h"}
    return from_url(str(url), client_options=client_options)  # ty:ignore[no-matching-overload]


def create_r2_store(
    bucket_name: str,
    prefix: pathlib.Path | None = None,
) -> ObjectStore:
    """
    Create the R2 store.

    Authentication is done via environment variables:
    - CLOUDFLARE_ACCOUNT_ID
    - R2_ACCESS_KEY_ID
    - R2_SECRET_ACCESS_KEY
    """
    account_id = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    access_key_id = os.environ["R2_ACCESS_KEY_ID"]
    secret_access_key = os.environ["R2_SECRET_ACCESS_KEY"]
    url = yarl.URL(f"https://{account_id}.r2.cloudflarestorage.com/{bucket_name}")
    if prefix:
        url /= str(prefix)
    logger.debug(f"Creating R2 store with URL: {url}")
    client_options = {"timeout": "1h"}
    return from_url(
        str(url),
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        client_options=client_options,
    )  # ty:ignore[no-matching-overload]


async def upload_file(store: ObjectStore, path: pathlib.Path) -> None:
    """Upload a file to the store."""
    await store.put_async(str(path), path)


async def export_to_store(
    store: ObjectStore,
    database_url: str,
    *,
    with_bundle: bool = False,
) -> None:
    """Export PostgreSQL/PostGIS tables to a store."""
    # Create a temporary directory to export the files.
    with tempfile.TemporaryDirectory() as tmpdir_name:
        tmpdir = pathlib.Path(tmpdir_name)
        local_files(
            database_url=database_url,
            export_dir=tmpdir,
            with_bundle=with_bundle,
        )

        # Create a local store.
        local_store = from_url(f"file://{tmpdir}")

        # Upload each file sequentially.
        # Runs under asyncio (not trio), and `tmpdir` is a local, short-lived
        # directory, so plain sync pathlib calls are used instead of trio.Path.
        for file in tmpdir.iterdir():  # noqa: ASYNC240
            # Skip directories and non-files.
            if not file.is_file():
                continue

            # Stream the file from the local store to the destination store.
            logger.debug(f"Uploading {file.name} to the store...")
            resp = await local_store.get_async(file.name)
            await store.put_async(file.name, resp)


async def export_to_s3_with_calver(
    bucket_name: str,
    database_url: str,
    country: str,
    city: str,
    region: str | None = None,
    *,
    with_bundle: bool = False,
) -> pathlib.Path:
    """Export PostgreSQL/PostGIS tables to a folder following the calver convention."""
    # Get the S3 bucket.
    bucket = get_s3_bucket(bucket_name)

    # Create the calver directory in the store.
    folder = mkdir_calver_directory_s3(bucket, country, city, region)
    logger.debug(
        f"Exporting results for {country}/{city}/{region} "
        f"to s3://{bucket_name}/{folder}..."
    )

    # Export the files to the store.
    return await export_to_s3(
        bucket_name=bucket_name,
        folder=folder,
        database_url=database_url,
        with_bundle=with_bundle,
    )


async def export_to_s3_with_custom_dir(
    bucket_name: str,
    database_url: str,
    custom_dir: pathlib.Path,
    *,
    with_bundle: bool = False,
) -> pathlib.Path:
    """Export PostgreSQL/PostGIS tables to a custom directory."""
    # Get the S3 bucket.
    bucket = get_s3_bucket(bucket_name)

    # Create the custom directory in the store.
    mkdir_s3(bucket, custom_dir)

    # Export the files to the store.
    return await export_to_s3(
        bucket_name=bucket_name,
        folder=custom_dir,
        database_url=database_url,
        with_bundle=with_bundle,
    )


async def export_to_s3(
    bucket_name: str,
    folder: pathlib.Path,
    database_url: str,
    *,
    with_bundle: bool = False,
) -> pathlib.Path:
    """Export PostgreSQL/PostGIS tables to a S3 directory."""
    # Export the files to the store.
    store = create_s3_store(bucket_name, folder)
    await export_to_store(store, database_url, with_bundle=with_bundle)
    return folder


async def export_to_r2_with_calver(
    bucket_name: str,
    database_url: str,
    country: str,
    city: str,
    region: str | None = None,
    *,
    with_bundle: bool = False,
) -> pathlib.Path:
    """Export PostgreSQL/PostGIS tables to a folder following the calver convention."""
    # Get the R2 bucket.
    bucket = get_r2_bucket(bucket_name)

    # Create the calver directory in the store.
    folder = mkdir_calver_directory_s3(bucket, country, city, region)

    # Export the files to the store.
    return await export_to_r2(
        bucket_name=bucket_name,
        folder=folder,
        database_url=database_url,
        with_bundle=with_bundle,
    )


async def export_to_r2_with_custom_dir(
    bucket_name: str,
    database_url: str,
    custom_dir: pathlib.Path,
    *,
    with_bundle: bool = False,
) -> pathlib.Path:
    """Export PostgreSQL/PostGIS tables to a custom directory."""
    # Get the R2 bucket.
    bucket = get_r2_bucket(bucket_name)

    # Create the custom directory in the store.
    mkdir_s3(bucket, custom_dir)

    # Export the files to the store.
    return await export_to_r2(
        bucket_name=bucket_name,
        folder=custom_dir,
        database_url=database_url,
        with_bundle=with_bundle,
    )


async def export_to_r2(
    bucket_name: str,
    folder: pathlib.Path,
    database_url: str,
    *,
    with_bundle: bool = False,
) -> pathlib.Path:
    """Export PostgreSQL/PostGIS tables to a R2 directory."""
    # Export the files to the store.
    store = create_r2_store(bucket_name, folder)
    await export_to_store(store, database_url, with_bundle=with_bundle)
    return folder
