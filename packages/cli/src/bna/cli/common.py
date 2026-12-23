"""Defines the values shared amongst the CLI modules."""

import pathlib
import re
from datetime import (
    UTC,
    datetime,
)
from importlib import metadata
from typing import (
    Annotated,
    TypedDict,
)
lazy from collections.abc import Callable

import typer
lazy from loguru import logger

from bna.lib import (
    constant,
    utils,
)
from bna.lib.core import analysis

# Default constants shared with the library.
DEFAULT_BUFFER = constant.DEFAULT_BUFFER
DEFAULT_CITY_FIPS_CODE = constant.DEFAULT_CITY_FIPS_CODE
DEFAULT_COMPUTE_PARTS = constant.DEFAULT_COMPUTE_PARTS
DEFAULT_MAX_TRIP_DISTANCE = constant.DEFAULT_MAX_TRIP_DISTANCE
DEFAULT_RETRIES = constant.DEFAULT_RETRIES

# Default constants specific to the CLI.
DEFAULT_BLOCK_POPULATION = 100
DEFAULT_BLOCK_SIZE = 500
DEFAULT_CITY_SPEED_LIMIT = 30
DEFAULT_CONTAINER_NAME = "brokenspoke-analyzer"
DEFAULT_DATA_DIR = pathlib.Path("./data").resolve()
DEFAULT_DOCKER_IMAGE = "azavea/pfb-network-connectivity:0.19.0"
DEFAULT_EXPORT_DIR = pathlib.Path("./results").resolve()
DEFAULT_LODES_YEAR = 2022
DEFAULT_WORLDPOP_YEAR: int = datetime.now(tz=UTC).year


def validate_region(country: str, region: str | None) -> str | None:
    """Ensure the region (state) is set and valid for US cities.

    All entry points should invoke this function, whether through
    the Typer ``_validate_region_from_cli`` callback on the
    ``common.Region`` type or directly, to ensure that a city
    reaches the library with a validated region.

    Parameters
    ----------
    country
        Country of the city; any alias of the USA counts as the USA.
    region
        Region of the city.

    Returns
    -------
    str | None
        The region value as provided, currently unmodified.

    Raises
    ------
    ValueError
        If the city is in the USA and:
            A region (state) was not provided or,
            The region (state) cannot be found.
    """
    if utils.is_usa(country):
        if not region:
            raise ValueError("the state is required for US cities")
        analysis.state_info(region)  # Raises ValueError if not found
    return region


def _validate_region_from_cli(ctx: typer.Context, region: str | None) -> str | None:
    """Wrap ``validate_region`` for use as typer callback."""
    country = ctx.params["country"]
    try:
        validate_region(country=country, region=region)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    else:
        return region


def resolve_fips_code(country: str, region: str | None, fips_code: str) -> str:
    """Return the FIPS code a city is analyzed with.

    All entry points should invoke this function, whether through the Typer
    callback ``_resolve_fips_code_from_cli`` on the ``common.FIPSCode`` type
    or directly, to ensure that a city reaches the library with the same
    FIPS code no matter how it was run.

    Parameters
    ----------
    country
        Country of the city; any alias of the USA counts as the USA.
    region
        Region (state) of the city.
    fips_code
        FIPS code given for the city.

    Returns
    -------
    str
        ``DEFAULT_CITY_FIPS_CODE`` for a non-US city, whatever was given;
        otherwise the FIPS code, left-padded with zeros to 7 digits.

    Raises
    ------
    ValueError
        If the city is in the USA and at least one of the following:
            A FIPS code was not provided;
            The FIPS code was not 1 to 7 ASCII digits;
            The region's (state's) FIPS code did not match the city's.

    Examples
    --------
    >>> resolve_fips_code("australia", "australia", "1")
    '0000000'
    >>> resolve_fips_code("usa", "arizona", "423620")
    '0423620'
    >>> resolve_fips_code("united states", "new mexico", "3570670")
    '3570670'
    """
    normalized_fips = fips_code.zfill(7)
    if not utils.is_usa(country) and normalized_fips != DEFAULT_CITY_FIPS_CODE:
        logger.warning(
            "[yellow]fips_code only applies to US cities and will be ignored!"
        )
        return DEFAULT_CITY_FIPS_CODE

    if utils.is_usa(country):
        if not bool(re.fullmatch(r"[0-9]{7}", normalized_fips)):
            raise ValueError(f"FIPS code must be 1 to 7 digits, got {fips_code!r}")
        if normalized_fips == DEFAULT_CITY_FIPS_CODE:
            raise ValueError("a FIPS code is required for US cities")
        state_abbrev, state_fips = analysis.state_info(region)
        if not normalized_fips.startswith(state_fips):
            raise ValueError(
                f"{normalized_fips!r} has state FIPS prefix {normalized_fips[:2]!r}, "
                f"which does not match the {state_abbrev} prefix {state_fips!r}"
            )

    return normalized_fips


def _resolve_fips_code_from_cli(ctx: typer.Context, fips_code: str) -> str:
    """Wrap ``resolve_fips_code`` for use as typer callback."""
    country: str = ctx.params["country"]
    region: str | None = ctx.params.get("region")
    try:
        return resolve_fips_code(country=country, region=region, fips_code=fips_code)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e


# Default Typer Arguments/Options.
BlockPopulation = Annotated[
    int,
    typer.Option(help="population of a synthetic block for non-US cities"),
]
BlockSize = Annotated[
    int,
    typer.Option(help="size of a synthetic block for non-US cities (in meters)"),
]
Buffer = Annotated[int, typer.Option(help="define the buffer area")]
CacheDir = Annotated[
    pathlib.Path | None,
    typer.Option(
        file_okay=False,
        dir_okay=True,
        exists=True,
        resolve_path=True,
        readable=True,
        help="path to the cache directory",
    ),
]
City = Annotated[str, typer.Argument()]
ComputeParts = Annotated[
    list[constant.ComputePart] | None,
    typer.Option(help="parts of the analysis to compute"),
]
ContainerName = Annotated[
    str | None,
    typer.Option(help="give a specific name to the container running the BNA"),
]
Country = Annotated[
    str, typer.Argument(is_eager=True, parser=utils.normalize_country_name)
]
DatabaseURL = Annotated[str, typer.Option(help="database URL", envvar="DATABASE_URL")]
DataDir = Annotated[
    pathlib.Path,
    typer.Option(
        file_okay=False,
        dir_okay=True,
        resolve_path=True,
        help="directory where the files to import are located",
    ),
]
DockerImage = Annotated[
    str | None,
    typer.Option(help="override the BNA Docker image"),
]


class ExportDirKwargs(TypedDict):
    """Keyword arguments shared by the export directory argument and option."""

    file_okay: bool
    dir_okay: bool
    writable: bool
    readable: bool
    help: str


export_dir_kwargs: ExportDirKwargs = {
    "file_okay": False,
    "dir_okay": True,
    "writable": True,
    "readable": True,
    "help": "directory where to export the results",
}
ExportDirArg = Annotated[pathlib.Path, typer.Argument(**export_dir_kwargs)]
ExportDirOpt = Annotated[pathlib.Path, typer.Option(**export_dir_kwargs)]
FIPSCode = Annotated[
    str,
    typer.Argument(
        help="US city FIPS code",
        callback=_resolve_fips_code_from_cli,
    ),
]
LODESYear = Annotated[
    int | None,
    typer.Option(help="year to use to retrieve US job data"),
]
MaxTripDistance = Annotated[int, typer.Option()]
Mirror = Annotated[
    str | None,
    typer.Option(help="use a mirror to fetch the US census files"),
]
NoCache = Annotated[
    bool | None,
    typer.Option("--no-cache", help="disable the cache folder"),
]
Region = Annotated[
    str | None,
    typer.Argument(
        help="world region (e.g., state, province, community, etc...)",
        is_eager=True,
        callback=_validate_region_from_cli,
    ),
]
Retries = Annotated[
    int, typer.Option(min=0, help="number of times to retry downloading files")
]
SpeedLimit = Annotated[
    int | None,
    typer.Option(min=1, help="override the city default speed limit (in mph)"),
]
State = Annotated[str | None, typer.Argument(help="US state")]
WithBundle = Annotated[bool, typer.Option(help="bundle all the files in a zip archive")]
WorldPopYear = Annotated[
    int,
    typer.Option(help="year to use to retrieve WorldPop data"),
]


def version_callback(distribution: str) -> Callable[..., None]:
    """Build a ``--version`` option callback for a distribution.

    The returned callback prints ``<distribution> version: <version>`` and
    exits when the flag is given. Click runs option callbacks on every
    invocation, so the version is only looked up when the flag is given:
    the rest of the command line never depends on the distribution metadata.

    Parameters
    ----------
    distribution
        Name of the installed distribution whose version to print.

    Returns
    -------
    Callable[..., None]
        A callback to pass to ``typer.Option(callback=...)``.

    Examples
    --------
    >>> callback = version_callback("bna-cli")
    >>> callback(value=False)
    """

    def _callback(*, value: bool) -> None:
        if value:
            version = metadata.version(distribution)
            typer.echo(f"{distribution} version: {version}")
            raise typer.Exit

    return _callback


def echo_cleaning_report(
    item_count: int, space_gb: float, *, dry_run: bool, include_hidden: bool
) -> None:
    """Print how many items a cleaning command removed and the space reclaimed.

    Every cleaning command (``bna cache clean``, ``bna-bench clean``) prints
    this same report on standard output.

    Parameters
    ----------
    item_count
        Number of files and folders removed, or to be removed in a dry run.
    space_gb
        Space reclaimed, or to be reclaimed in a dry run, in GB.
    dry_run
        Whether nothing was removed, which adds a preview header.
    include_hidden
        Whether hidden items (starting with ``.``) were removed too.

    Examples
    --------
    >>> echo_cleaning_report(3, 0.515, dry_run=True, include_hidden=True)
    === DRY RUN PREVIEW ===
    Deleted 3 items (including hidden)
    Space reclaimed: 0.515 GB
    >>> echo_cleaning_report(27, 18.246, dry_run=False, include_hidden=False)
    Deleted 27 items (excluding hidden)
    Space reclaimed: 18.246 GB
    """
    if dry_run:
        typer.echo("=== DRY RUN PREVIEW ===")
    hidden = "including" if include_hidden else "excluding"
    typer.echo(f"Deleted {item_count} items ({hidden} hidden)")
    typer.echo(f"Space reclaimed: {space_gb} GB")
