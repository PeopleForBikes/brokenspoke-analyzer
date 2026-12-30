"""Define functions that will be use to ingest the data."""

import pathlib
import re
import subprocess
from enum import Enum
from importlib import resources

from loguru import logger
from sqlalchemy import text
lazy from sqlalchemy.engine import Engine

from bna.lib import (
    constant,
    utils,
)
from bna.lib.core import (
    analysis,
    runner,
)
from bna.lib.database import dbcore

# Define table constants.
BOUNDARY_TABLE = "neighborhood_boundary"
CENSUS_BLOCKS_TABLE = "neighborhood_census_blocks"
CITY_SPEED_TABLE = "city_speed"
STATE_SPEED_TABLE = "state_speed"
RESIDENTIAL_SPEED_LIMIT_TABLE = "residential_speed_limit"
US_MIN_OVERLAP_RATIO = 0.5
INTERNATIONAL_MIN_OVERLAP_RATIO = 0.25
script_dir = resources.files("bna.lib.scripts")

# https://gis.stackexchange.com/questions/48949/epsg-3857-or-4326-for-web-mapping
# The data in Open Street Map database is stored in a gcs with units decimal
# degrees & datum of wgs84. (EPSG: 4326)
ESPG_4326 = 4326


def import_and_transform_shapefile(
    *,
    engine: Engine,
    output_srid: int,
    shapefile: pathlib.Path,
    table: str,
    input_srid: int | None = ESPG_4326,
) -> None:
    """Import a shapefile into PostGIS with shp2pgsql."""
    logger.info(f"Importing {shapefile} into {table} with SRID {input_srid}")
    database_url = engine.engine.url.set(drivername="postgresql").render_as_string(
        hide_password=False,
    )

    # Note(rgreinho): I was not able to validate that this is truly needed, but
    # since it was in the original script, I added it back here. It would
    # require move investigation to ensure we do not need this line.
    #
    # Create the table first to prevent the transform_query to fail.
    shp2pgsql_cmd = [
        "shp2pgsql",
        "-p",
        "-I",
        "-D",
        "-s",
        str(input_srid),
        str(shapefile),
        table,
    ]
    logger.debug(f"{' '.join(shp2pgsql_cmd)}")
    shp2pgsql = subprocess.run(
        shp2pgsql_cmd,
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    subprocess.run(
        ["psql", database_url],
        input=shp2pgsql.stdout,
        capture_output=True,
        check=True,
        text=True,
    )

    # Drop the table and creates a new one with the data in the Shape file.
    shp2pgsql_cmd.remove("-p")
    shp2pgsql_cmd.insert(1, "-d")
    logger.debug(f"{' '.join(shp2pgsql_cmd)}")
    shp2pgsql = subprocess.run(
        shp2pgsql_cmd,
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    # TODO(rgreinho): capture_output should be False in debug mode in order to
    # display the output on the screen.
    subprocess.run(
        ["psql", database_url],
        input=shp2pgsql.stdout,
        capture_output=True,
        check=True,
        text=True,
    )

    # Reproject the geometry to the `output_srid`.
    transform_query = (
        f"ALTER TABLE {table} "
        f"ALTER COLUMN geom TYPE geometry(MultiPolygon,{output_srid}) "
        f"USING ST_Force2d(ST_Transform(geom,{output_srid}))"
    )
    dbcore.execute_query(engine, transform_query)


def delete_block_outside_buffer(
    engine: Engine, *, min_overlap_ratio: float = US_MIN_OVERLAP_RATIO
) -> None:
    """Delete the blocks which are outside the boundaries+buffer."""
    query = (
        "DELETE FROM neighborhood_census_blocks AS blocks "
        "USING neighborhood_boundary AS boundary "
        "WHERE (NOT ST_Intersects(blocks.geom, boundary.geom)) "
        "OR (ST_AREA(ST_INTERSECTION(blocks.geom, boundary.geom)) / "
        f"ST_AREA(blocks.geom)) < {min_overlap_ratio}"
    )
    dbcore.execute_query(engine, query)


def delete_water_blocks(engine: Engine) -> None:
    """Delete the water blocks located within the city boundaries."""
    query = f"DELETE FROM {CENSUS_BLOCKS_TABLE} AS blocks WHERE blocks.aland20 = 0;"
    dbcore.execute_query(engine, query)


def retrieve_population(engine: Engine) -> int:
    """Retrieve the population from the imported census data."""
    with engine.connect() as conn:
        result = conn.execute(text("SELECT SUM(pop20) FROM neighborhood_census_blocks"))
        return int(result.scalar_one())


def import_neighborhood(
    *,
    boundary_file: pathlib.Path,
    country: str,
    engine: Engine,
    output_srid: int,
    population_file: pathlib.Path,
) -> None:
    """
    Import neighborhood data.

    This function is idempotent. The data will be recreated every time.
    """
    logger.debug(f"{country=}")
    logger.debug(f"{output_srid=}")
    logger.debug(f"{boundary_file=}")
    logger.debug(f"{population_file=}")

    # Import neighborhood boundary.
    logger.info("Importing neighborhood boundary...")
    import_and_transform_shapefile(
        engine=engine,
        output_srid=output_srid,
        shapefile=boundary_file,
        table=BOUNDARY_TABLE,
    )

    # Import census blocks.
    # By convention, this file is always named `population.shp`.
    logger.info("Importing census blocks...")
    import_and_transform_shapefile(
        engine=engine,
        output_srid=output_srid,
        shapefile=population_file,
        table=CENSUS_BLOCKS_TABLE,
    )

    # Discard blocks outside of the boundary+buffer.
    logger.info("Removing blocks outside buffer...")
    overlap_ratio = (
        US_MIN_OVERLAP_RATIO
        if utils.is_usa(country)
        else INTERNATIONAL_MIN_OVERLAP_RATIO
    )
    delete_block_outside_buffer(engine, min_overlap_ratio=overlap_ratio)

    # For US cities, remove the water blocks.
    if utils.is_usa(country):
        logger.info("Removing water blocks...")
        delete_water_blocks(engine)

    # Ensure there are inhabitants within the boundaries.
    logger.info("Retrieving the population...")
    population = retrieve_population(engine)
    logger.debug(f"{population=}")
    if population == 0:
        raise ValueError("the population cannot be equal to zero")


class LODESPart(Enum):
    """Represent the part of the state file."""

    MAIN = "main"
    AUX = "aux"


def load_jobs(engine: Engine, lodes_part: LODESPart, csvfile: pathlib.Path) -> None:
    """Load employment data from the US census website."""
    # Create table.
    table = f"state_od_{lodes_part.value}_JT00"
    query = (
        f"DROP TABLE IF EXISTS {table};"
        f"CREATE TABLE {table} ("
        "w_geocode varchar(15),"
        "h_geocode varchar(15),"
        "S000 integer,"
        "SA01 integer,"
        "SA02 integer,"
        "SA03 integer,"
        "SE01 integer,"
        "SE02 integer,"
        "SE03 integer,"
        "SI01 integer,"
        "SI02 integer,"
        "SI03 integer,"
        "createdate varchar(32));"
    )
    dbcore.execute_query(engine, query)

    # Load the data from the CSV file.
    dbcore.import_csv_file_with_header(engine, csvfile, table)


def retrieve_boundary_box(engine: Engine) -> tuple[float, float, float, float]:
    """Retrieve the city boundary box."""
    query = (
        f"SELECT ST_Extent(ST_Transform(geom, {ESPG_4326})) FROM {CENSUS_BLOCKS_TABLE};"
    )
    with engine.connect() as conn:
        result = conn.execute(text(query))
        row = result.first()
        res = ", ".join(row[0][4:-1].split())  # ty:ignore[not-subscriptable]
        split_res = res.split(",")
        return (
            float(split_res[0]),
            float(split_res[1]),
            float(split_res[2]),
            float(split_res[3]),
        )


def latest_prepared_lodes_year(input_dir: pathlib.Path, state_abbrev: str) -> int:
    """
    Return the latest year of the LODES files prepared for a US state.

    Only the years with every part of the data count. The files are the ones
    ``bna prepare`` stored, so that no network access is needed.

    Parameters:
        input_dir: the folder of the prepared files.
        state_abbrev: the state's two-letter abbreviation.

    Returns:
        The year.

    Raises:
        FileNotFoundError: the folder holds no complete year for the state.

    Examples:
        >>> import pathlib
        >>> import tempfile
        >>> with tempfile.TemporaryDirectory() as tmp:
        ...     input_dir = pathlib.Path(tmp)
        ...     for name in ("nm_od_main_JT00_2022.csv", "nm_od_aux_JT00_2022.csv"):
        ...         (input_dir / name).touch()
        ...     latest_prepared_lodes_year(input_dir, "NM")
        2022
    """
    state_abbrev = state_abbrev.lower()
    years_by_part = []
    for part in LODESPart:
        pattern = re.compile(
            rf"{re.escape(state_abbrev)}_od_{part.value}_JT00_(\d{{4}})\.csv"
        )
        matches = (pattern.fullmatch(p.name) for p in input_dir.iterdir())
        years_by_part.append({int(m[1]) for m in matches if m})
    years = set.intersection(*years_by_part)
    if not years:
        raise FileNotFoundError(
            f"no complete LODES job data for the state of '{state_abbrev}' in "
            f"{input_dir}: run `bna prepare` first"
        )
    return max(years)


async def import_jobs(
    engine: Engine,
    state_abbrev: str,
    lodes_year: int | None,
    input_dir: pathlib.Path,
) -> None:
    """
    Import all jobs from US census data.

    This function is idempotent. The data will be recreated every time. Without a
    year, the latest one prepared in the input folder is imported.
    """
    state_abbrev = state_abbrev.lower()
    # Puerto Rico is part of the US but the US Census Bureau never collected
    # employment data. As a result we are just skipping it.
    if not analysis.has_jobs_data(state_abbrev):
        logger.warning(f"There is no LODES data for '{state_abbrev}'")
        return

    # Use the latest prepared LODES year if not specified.
    if not lodes_year:
        lodes_year = latest_prepared_lodes_year(input_dir, state_abbrev)

    for part in LODESPart:
        csvfile = input_dir / f"{state_abbrev}_od_{part.value}_JT00_{lodes_year}.csv"
        csvfile = csvfile.resolve(strict=True)
        logger.debug(f"Importing job file: {csvfile}")
        if not csvfile.exists():
            raise ValueError(f"the job data file {csvfile} was not found")
        load_jobs(engine, part, csvfile)


def retrieve_state_speed_limit(engine: Engine, state_fips: str) -> str | None:
    """Retrieve the state speed limit from the imported speed limit data."""
    query = f"SELECT speed FROM state_speed WHERE fips_code_state = '{state_fips}';"
    return retrieve_speed_limit(engine, query)


def retrieve_city_speed_limit(engine: Engine, city_fips: str) -> str | None:
    """Retrieve the city speed limit from the imported speed limit data."""
    query = f"SELECT speed FROM city_speed WHERE fips_code_city = '{city_fips}';"
    return retrieve_speed_limit(engine, query)


def retrieve_speed_limit(engine: Engine, query: str) -> str | None:
    """Retrieve the speed limit from the imported speed limit data."""
    with engine.connect() as conn:
        result = conn.execute(text(query))
        row = result.first()
        return str(row.speed).strip() if row else None


def manage_speed_limits(
    engine: Engine,
    state_fips: str,
    city_fips: str,
    state_speed_limits_csv: pathlib.Path,
    city_speed_limits_csv: pathlib.Path,
    city_speed_limit_override: int | None = None,
) -> None:
    """Manage the state and city speed limits.."""
    # Prepare speed tables.
    with resources.as_file(
        script_dir / "sql" / "speed_tables.sql"
    ) as speed_table_script:
        dbcore.execute_sql_file(engine, speed_table_script)

    # Manage state speed limit.
    logger.info("Importing state speed limits...")
    state_default_speed_limit = None
    if state_fips != runner.NON_US_STATE_FIPS:
        dbcore.import_csv_file_with_header(
            engine,
            state_speed_limits_csv,
            STATE_SPEED_TABLE,
        )
        state_default_speed_limit = retrieve_state_speed_limit(engine, state_fips)
    logger.debug(
        f'The speed limit for the state "{state_fips}" is {state_default_speed_limit}.',
    )

    # Manage city speed limit.
    logger.info("Importing city speed limits...")
    city_default_speed_limit = None
    if city_speed_limit_override:
        city_default_speed_limit = city_speed_limit_override
    else:
        dbcore.import_csv_file_with_header(
            engine,
            city_speed_limits_csv,
            CITY_SPEED_TABLE,
        )
        city_default_speed_limit = retrieve_city_speed_limit(engine, city_fips)
    logger.debug(
        f'The speed limit for the city "{city_fips}" is {city_default_speed_limit}.',
    )

    # Save default values.
    logger.info("Saving speed limits into the database...")
    save_speed_limits(
        engine,
        state_fips,
        city_fips,
        state_default_speed_limit,
        city_default_speed_limit,
    )

    # Validate data to prevent moving forward with corrupted values.
    logger.info("Validating the speed data...")
    retrieve_default_speed_limit(engine)


def save_speed_limits(
    engine: Engine,
    state_fips: str,
    city_fips: str,
    state_speed: int | str | None,
    city_speed: int | str | None,
) -> None:
    """Save the speed limits of the city into the residential speed limit table.

    The values are bound as parameters, so that the FIPS codes are stored as
    the strings they are: written as SQL literals, ``04`` and ``0000000`` would
    be read as the integers 4 and 0, and stored without their leading zeros.

    Parameters
    ----------
    engine
        Engine of the database.
    state_fips
        FIPS code of the state, ``00`` for a non-US city.
    city_fips
        FIPS code of the city, 7 digits, ``0000000`` for a non-US city.
    state_speed
        Default speed limit of the state, if any.
    city_speed
        Default speed limit of the city, if any.
    """
    query = text(
        f"INSERT INTO {RESIDENTIAL_SPEED_LIMIT_TABLE} "
        "(state_fips_code, city_fips_code, state_speed, city_speed) "
        "VALUES (:state_fips, :city_fips, :state_speed, :city_speed);"
    )
    with engine.begin() as conn:
        conn.execute(
            query,
            {
                "state_fips": state_fips,
                "city_fips": city_fips,
                "state_speed": int(state_speed) if state_speed else None,
                "city_speed": int(city_speed) if city_speed else None,
            },
        )


def retrieve_default_speed_limit(engine: Engine) -> int:
    """Retrieve the default residential speed limit.

    Returns the city default if set, otherwise the state default.

    Raises:
        ValueError: If the table is empty, or if both the city and state
            speeds are NULL.
    """
    query = f"SELECT state_speed, city_speed FROM {RESIDENTIAL_SPEED_LIMIT_TABLE};"
    with engine.connect() as conn:
        row = conn.execute(text(query)).first()

        if row is None:
            raise ValueError(
                f"no value found in the {RESIDENTIAL_SPEED_LIMIT_TABLE} table"
            )

        state_speed = int(row.state_speed) if row.state_speed is not None else None
        city_speed = int(row.city_speed) if row.city_speed is not None else None
        logger.debug(f"{state_speed=} | {city_speed=}")

        if city_speed is not None:
            return city_speed
        if state_speed is not None:
            return state_speed

        raise ValueError(
            f"both state_speed and city_speed are NULL in the "
            f"{RESIDENTIAL_SPEED_LIMIT_TABLE} table"
        )


def rename_neighborhood_tables(engine: Engine) -> None:
    """Rename neighborhood tables."""
    query = (
        "ALTER TABLE received.neighborhood_ways_vertices_pgr "
        "RENAME TO neighborhood_ways_intersections;"
    )
    query += (
        "ALTER TABLE received.neighborhood_ways_intersections "
        "RENAME CONSTRAINT neighborhood_ways_vertices_pgr_osm_id_key "
        "TO neighborhood_vertex_id;"
    )
    query += (
        "ALTER TABLE scratch.neighborhood_cycwys_ways_vertices_pgr "
        "RENAME CONSTRAINT neighborhood_cycwys_ways_vertices_pgr_osm_id_key "
        "TO neighborhood_vertex_id;"
    )
    dbcore.execute_query(engine, query)


def move_tables(engine: Engine) -> None:
    """Move some tables to the "received" schema."""
    query = "ALTER TABLE generated.neighborhood_osm_full_line SET SCHEMA received;"
    query += "ALTER TABLE generated.neighborhood_osm_full_point SET SCHEMA received;"
    query += "ALTER TABLE generated.neighborhood_osm_full_polygon SET SCHEMA received;"
    query += "ALTER TABLE generated.neighborhood_osm_full_roads SET SCHEMA received;"
    dbcore.execute_query(engine, query)


def import_osm_data(
    engine: Engine,
    osm_file: pathlib.Path,
    output_srid: int,
    state_fips: str,
    city_fips: str,
    state_speed_limits_csv: pathlib.Path,
    city_speed_limits_csv: pathlib.Path,
    city_speed_limit_override: int | None = None,
) -> None:
    """
    Import data related to OSM.

    Remark: can only be run afer `import_neighborhood()`. It requires some table to
    exist to compute the boundary box.
    """
    database_url = engine.engine.url.set(drivername="postgresql").render_as_string(
        hide_password=False,
    )

    # Define the BBOX and clip the data.
    # Note(rgreinho): Normally these 2 steps are useless now since we clip the
    # data during the "prepare" phase. But we still need to validate this hypothesis.
    logger.debug("Clipping the OSM data...")
    bbox = retrieve_boundary_box(engine)
    logger.debug(f"{bbox=}")
    clipped_osm_file = runner.run_osm_convert(osm_file, bbox)

    # Ensure the file does not have backslashes.
    # Note(rgreinho): do we still need this step too?

    # Import the osm with highways.
    dir_ = pathlib.Path(script_dir._paths[0])  # # ty:ignore[missing-attribute]
    logger.info("Importing OSM data with highways...")
    runner.run_osm2pgrouting(
        database_url,
        "received",
        "neighborhood_",
        dir_ / "mapconfig_highway.xml",
        clipped_osm_file,
    )

    # Import the osm with cycleways that the above misses (bug in osm2pgrouting).
    # Note(rgreinho): is this still true?
    logger.info("Importing OSM data with cycleways...")
    runner.run_osm2pgrouting(
        database_url,
        "scratch",
        "neighborhood_cycwys_",
        dir_ / "mapconfig_cycleway.xml",
        clipped_osm_file,
    )

    # Rename a few tables.
    logger.info("Renaming tables...")
    rename_neighborhood_tables(engine)

    # Import full osm to fill out additional data needs not met by osm2pgrouting.
    logger.info("Importing all OSM data...")
    runner.run_osm2pgsql(
        database_url,
        output_srid,
        dir_ / "pfb.style",
        clipped_osm_file,
    )

    # Manage speed limits.
    logger.info("Importing speed limits...")
    manage_speed_limits(
        engine,
        state_fips,
        city_fips,
        state_speed_limits_csv,
        city_speed_limits_csv,
        city_speed_limit_override,
    )


async def import_all(
    engine: Engine,
    country: str,
    output_srid: int,
    boundary_file: pathlib.Path,
    population_file: pathlib.Path,
    input_dir: pathlib.Path,
    osm_file: pathlib.Path,
    state_speed_limits_csv: pathlib.Path,
    city_speed_limits_csv: pathlib.Path,
    city_fips: str,
    state: str | None = None,
    lodes_year: int | None = None,
    city_speed_limit_override: int | None = None,
) -> None:
    """Import all the data."""
    import_neighborhood(
        boundary_file=boundary_file,
        country=country,
        engine=engine,
        output_srid=output_srid,
        population_file=population_file,
    )
    state_abbrev, state_fips, run_import_jobs = analysis.derive_state_info(state)
    logger.debug(f"{run_import_jobs=}")
    if run_import_jobs:
        await import_jobs(engine, state_abbrev, lodes_year, input_dir)
    import_osm_data(
        engine,
        osm_file,
        output_srid,
        state_fips,
        city_fips,
        state_speed_limits_csv,
        city_speed_limits_csv,
        city_speed_limit_override,
    )


def neighborhood_wrapper(
    *,
    city: str,
    country: str,
    data_dir: pathlib.Path,
    database_url: str,
    region: str,
) -> None:
    """
    Wrap the `import_neighborhood` .

    Wrap the `import_neighborhood` function to allow calling it with only parameters
    that cannot be computed.
    """
    # Handles us/usa as the same country.
    country = utils.normalize_country_name(country)

    # Ensure US/USA cities have the right parameters.
    if utils.is_usa(country) and not region:
        raise ValueError("`state` is required for US cities")

    # Prepare the database connection.
    engine = dbcore.create_psycopg_engine(database_url)

    # Prepare the files to import.
    _, _, slug = analysis.osmnx_query(country, city, region)
    boundary_file = data_dir / f"{slug}.shp"
    population_file = data_dir / "population.shp"

    # compute the output SRID from the boundary file.
    output_srid = utils.get_srid(boundary_file.resolve(strict=True))
    logger.debug(f"{output_srid=}")

    # Import the neighborhood data.
    import_neighborhood(
        boundary_file=boundary_file.resolve(),
        country=country,
        engine=engine,
        output_srid=output_srid,
        population_file=population_file.resolve(strict=True),
    )


async def jobs_wrapper(
    *,
    data_dir: pathlib.Path,
    database_url: str,
    lodes_year: int | None,
    state_abbreviation: str,
) -> None:
    """
    Wrap the `import_jobs` function.

    Wrap the `import_jobs` function to allow calling it with only parameters that cannot
    be computed.
    """
    # validate the US state.
    state_abbreviation_len = 2
    state_abbreviation = state_abbreviation.lower()
    if len(state_abbreviation) != state_abbreviation_len:
        raise ValueError("a state abbreviation must be 2 letter long")

    # Prepare the database connection.
    engine = dbcore.create_psycopg_engine(database_url)

    # Import the jobs.
    await import_jobs(engine, state_abbreviation, lodes_year, data_dir)


def osm_wrapper(
    *,
    city: str,
    country: str,
    data_dir: pathlib.Path,
    database_url: str,
    fips_code: str,
    region: str,
    city_speed_limit_override: int | None = None,
) -> None:
    """
    Wrap the `import_osm_data` function.

    Wrap the `import_osm_data` function to allow calling it with only parameters that
    cannot be computed.
    """
    # Prepare the database connection.
    engine = dbcore.create_psycopg_engine(database_url)

    # Handles us/usa as the same country.
    country = utils.normalize_country_name(country)

    # Prepare the files to import.
    _, _, slug = analysis.osmnx_query(country, city, region)
    boundary_file = data_dir / f"{slug}.shp"
    osm_file = data_dir / f"{slug}.osm"
    state_speed_limits_csv = data_dir / "state_fips_speed.csv"
    city_speed_limits_csv = data_dir / "city_fips_speed.csv"

    # Compute the output SRID from the boundary file.
    output_srid = utils.get_srid(boundary_file.resolve(strict=True))
    logger.debug(f"{output_srid=}")

    # Derive state FIPS code from state name.
    _, state_fips, _ = analysis.derive_state_info(region)

    # Import the OSM data.
    import_osm_data(
        engine,
        osm_file,
        output_srid,
        state_fips,
        fips_code,
        state_speed_limits_csv,
        city_speed_limits_csv,
        city_speed_limit_override,
    )


async def all_wrapper(
    *,
    city: str,
    country: str,
    data_dir: pathlib.Path,
    database_url: str,
    fips_code: str = constant.DEFAULT_CITY_FIPS_CODE,
    region: str,
    lodes_year: int | None = None,
    city_speed_limit_override: int | None = None,
) -> None:
    """
    Wrap the all the `import_*` functions.

    Wrap the all the `import_*` functions to allow calling them with only parameters
    that cannot be computed.
    """
    # Import neighborhood data.
    neighborhood_wrapper(
        city=city,
        country=country,
        data_dir=data_dir,
        database_url=database_url,
        region=region,
    )

    # Import job data.
    state_abbreviation, _, import_jobs = analysis.derive_state_info(region)
    if import_jobs:
        await jobs_wrapper(
            data_dir=data_dir,
            database_url=database_url,
            lodes_year=lodes_year,
            state_abbreviation=state_abbreviation,
        )

    # Import OSM data.
    osm_wrapper(
        city=city,
        country=country,
        data_dir=data_dir,
        database_url=database_url,
        fips_code=fips_code,
        region=region,
        city_speed_limit_override=city_speed_limit_override,
    )
