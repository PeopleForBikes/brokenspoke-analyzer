"""Define functions used to perform an analysis."""

import csv
import os
import random
import string
import warnings
import zipfile
lazy import pathlib

import geopandas as gpd
import numpy as np
import shapely
from slugify import slugify

from bna.lib import (
    constant,
    utils,
)
from bna.lib.core import (
    runner,
)

warnings.filterwarnings("ignore")


def osmnx_query(
    country: str,
    city: str,
    state: str | None = None,
) -> tuple[dict[str, str], str, str]:
    """
    Prepare the osmnx.

    Returns: the OSMNX query and its slugified version.

    Example:
        >>> osmnx_query("united states", "santa rosa", "new mexico")
        ({'city': 'santa rosa', 'country': 'united states', 'state': 'new mexico'}, 'santa rosa, new mexico, united states', 'santa-rosa-new-mexico-united-states')

        >>> osmnx_query("malta", "valletta")
        ({'city': 'valletta', 'country': 'malta'}, 'valletta, malta', 'valletta-malta')
    """  # noqa: E501
    if country == state:
        state = None
    q = ", ".join(filter(None, [city, state, country]))
    slug = slugify(q)
    structured_query = {
        "city": city,
        "country": country,
    }

    if state:
        structured_query["state"] = state

    return (structured_query, q, slug)


def prepare_city_file(
    output_dir: pathlib.Path,
    region_file_path: pathlib.Path,
    boundary_file_path: pathlib.Path,
    pfb_osm_file: pathlib.Path,
) -> None:
    """
    Prepare the city OSM file.

    Use osmium to extract the content limited by the polygon file from the region file.
    """
    pfb_osm_file_path = output_dir / pfb_osm_file
    if not pfb_osm_file_path.exists():
        runner.run_osmium_extract(
            boundary_file_path.resolve(),
            region_file_path.resolve(),
            pfb_osm_file_path.resolve(),
        )


def state_info(state: str) -> tuple[str, str]:
    """
    Given a state, returns the corresponding abbreviation and FIPS code.

    The District of Columbia is also recognized as a state.

    Examples:
        >>> assert ("TX", "48") == state_info("texas")
        >>> assert ("DC", "11") == state_info("district of columbia")
    """
    # Ensure DC is considered a US state.
    # https://github.com/unitedstates/python-us/issues/67
    os.environ["DC_STATEHOOD"] = "1"
    from us import states  # noqa: PLC0415

    # Lookup for the state name.
    if not state:
        raise ValueError("the state to lookup was not specified")
    state_map = states.mapping("name", "abbr")
    abbrev = state_map.get(state.title().replace(" Of ", " of "))
    if not abbrev:
        raise ValueError(f"cannot find state: {state}")

    # Lookup for the state info.
    st = states.lookup(abbrev)
    if not st:
        raise ValueError(f"cannot find state info for: {state}, {abbrev}")
    fips = st.fips
    if not fips:
        raise ValueError(f"cannot find FIPS code for: {state}, {abbrev}")

    return (abbrev, fips)


def derive_state_info(state: str | None) -> tuple[str, str, bool]:
    """
    Derive state information.

    Returns the state abbreviation, the state fips, and whether the job
    information can be retrieved from the US census.

    Examples:
        >>> assert ("TX", "48", True) == derive_state_info("texas")
        >>> assert ("ZZ", "0", False) == derive_state_info("spain")
    """
    try:
        if not state:
            raise ValueError("no 'state' was provided")  # noqa: TRY301
        state_abbrev, state_fips = state_info(state)

        # The US Census Bureau never collected employment data for the following
        # FIPS codes, so we are just skipping them.
        run_import_jobs = state_fips not in {"60", "66", "69", "72", "78"}
    except ValueError:
        run_import_jobs = False
        state_abbrev, state_fips = (
            runner.NON_US_STATE_ABBREV,
            runner.NON_US_STATE_FIPS,
        )
    return (state_abbrev, state_fips, run_import_jobs)


def ensure_gdf_class_boundary(gdf: gpd.GeoDataFrame) -> None:
    """Ensure the GeoDataFrame class is "boundary"."""
    gdf_class = gdf["class"].iloc[0]
    if gdf_class != constant.GDF_CLASS_BOUNDARY:
        raise TypeError(f"invalid result class: {gdf_class}")


# pylint: disable=too-many-locals
def create_synthetic_population(
    area: gpd.GeoDataFrame,
    length: int,
    width: int,
    population: int | None = 100,
) -> gpd.GeoDataFrame:
    """
    Create a grid representing the synthetic population.

    :param GeoDataFrame area: area to grid
    :param int length: length of a cell of the grid in meters
    :param int width: width of a cell of the grid in meters
    :param int population: population to inject in each cell
    :returns: a GeoDataFrame representing the synthetic population.
    :rtype: GeoDataFrame
    """
    # Project the area into mercator.
    mercator_area = area.to_crs(utils.PSEUDO_MERCATOR_CRS)

    # Prepare the rows and columns.
    xmin, ymin, xmax, ymax = mercator_area.total_bounds
    cols = list(np.arange(xmin, xmax + width, width))
    rows = list(np.arange(ymin, ymax + length, length))

    # Extract all the boundaries.
    boundaries = mercator_area.geometry.explode(index_parts=True)

    # Compute the cells.
    cells = []
    for col in cols[:-1]:
        for row in rows[:-1]:
            # Create a new grid cell.
            cell = shapely.geometry.Polygon(
                [
                    (col, row),
                    (col + width, row),
                    (col + width, row + length),
                    (col, row + length),
                ],
            )

            # Append it if it intersects with the biggest region.
            if any(map(cell.intersects, boundaries)):
                cells.append(cell)

    # Create a geodataframe made of the cells overlapping with the area.
    # Add new columns to simulate US census data.
    blockid_len = 15
    grid = gpd.GeoDataFrame(
        {
            "geometry": cells,
            "POP20": population,
            "GEOID20": [
                "".join(
                    random.choice(string.ascii_lowercase)  # noqa: S311
                    for x in range(blockid_len)
                )
                for _ in range(len(cells))
            ],
        },
        crs=utils.PSEUDO_MERCATOR_CRS,
    )  # ty:ignore[no-matching-overload]

    return grid.to_crs(area.crs)


def create_synthetic_population_from_file(
    boundary_file: pathlib.Path,
    block_size: int,
    population: int,
) -> gpd.GeoDataFrame:
    """
    Create the synthetic population of the area stored in a file.

    The area is divided into square blocks (see `create_synthetic_population`).

    Parameters:
        boundary_file: file containing the boundaries of the area
        block_size: length of the side of a block in meters
        population: population to inject in each block

    Returns:
        A GeoDataFrame representing the synthetic population.
    """
    area = gpd.read_file(boundary_file)
    return create_synthetic_population(
        area, block_size, block_size, population=population
    )


def change_speed_limit(
    output: pathlib.Path,
    city: str,
    state_abbrev: str,
    speed: int,
) -> None:
    """Change the speed limit."""
    speedlimit_csv = output / "city_fips_speed.csv"
    speedlimit_csv.write_text(
        f"city,state,fips_code_city,speed\n{city},{state_abbrev.lower()},{0:07},{speed}\n",
    )


def set_city_speed_limit(
    output: pathlib.Path,
    city: str,
    state_abbrev: str,
    fips_code: str,
    speed: int,
) -> None:
    """Override the speed limit of a US city in the city speed limit file.

    The row of the city is replaced (duplicate rows of the same city are dropped),
    or added when the city has none. The other rows are kept as they are.
    """
    speedlimit_csv = output / "city_fips_speed.csv"
    fieldnames = ["city", "state", "fips_code_city", "speed"]
    rows: list[dict[str, str]] = []
    if speedlimit_csv.exists():
        with speedlimit_csv.open(newline="") as f:
            rows = list(csv.DictReader(f))
    override = {
        "city": city,
        "state": state_abbrev.lower(),
        "fips_code_city": fips_code,
        "speed": str(speed),
    }
    fips = fips_code.strip().lstrip("0")
    # Replace the city row and drop duplicates, so the import cannot pick a stale speed.
    kept: list[dict[str, str]] = []
    replaced = False
    for row in rows:
        if row["fips_code_city"].strip().lstrip("0") != fips:
            kept.append(row)
        elif not replaced:
            kept.append(override)
            replaced = True
    if not replaced:
        kept.append(override)
    rows = kept
    with speedlimit_csv.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def simulate_census_blocks(
    output: pathlib.Path,
    synthetic_population: gpd.GeoDataFrame,
) -> None:
    """Simulate census blocks."""
    tabblock = "population"
    synthetic_population_shp = output / f"{tabblock}.shp"
    synthetic_population.to_file(synthetic_population_shp)
    shapefile_parts = [
        output / f"{tabblock}.{suffix}"
        for suffix in ["cpg", "dbf", "prj", "shp", "shx"]
    ]
    # The shapefile components must be zipped at the root of one zip archive.
    # https://github.com/azavea/pfb-network-connectivity/blob/a9a4bc9546e1c798c6a6e11ee57dcca5db438f3e/src/analysis/import/import_neighborhood.sh#L112-L114
    synthetic_population_zip = output / f"{tabblock}.zip"
    with zipfile.ZipFile(synthetic_population_zip, "w") as z:
        for f in shapefile_parts:
            z.write(f, arcname=f.name)
