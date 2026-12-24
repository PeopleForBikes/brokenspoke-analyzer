"""Defines the values shared amongst the CLI modules."""

import logging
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
from loguru import logger
from rich.console import Console
from rich.logging import RichHandler
from rich.markup import escape

from bna.lib import (
    constant,
    utils,
)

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

# Level of the logger, set by `configure_logging`.
log_level = logging.WARNING


def normalize_fips_code(value: str) -> str:
    """Left-pad a FIPS code with zeros to 7 digits.

    Non-US cities use ``0000000``, so a code given as ``0`` must reach the
    library in that same form.

    Parameters
    ----------
    value
        FIPS code given on the command line.

    Returns
    -------
    str
        The FIPS code, left-padded with zeros to 7 digits.

    Raises
    ------
    typer.BadParameter
        If the code is empty, contains a character other than ``0-9``, or is
        longer than 7 digits.

    Examples
    --------
    >>> normalize_fips_code("0")
    '0000000'
    >>> normalize_fips_code("123456")
    '0123456'
    >>> normalize_fips_code("3570670")
    '3570670'
    """
    if not re.fullmatch(r"[0-9]{1,7}", value):
        raise typer.BadParameter(f"FIPS code must be at most 7 digits, got {value!r}")
    return value.zfill(7)


def resolve_fips_code(country: str, region: str | None, fips_code: str) -> str:
    """Return the FIPS code a city is analyzed with.

    Every entry point applies these rules, so that a city reaches the library
    with the same code whichever command, or ``bna-batch``, ran it: a non-US
    city always uses ``DEFAULT_CITY_FIPS_CODE``, and a US city its own code,
    left-padded with zeros to 7 digits.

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
        If the city is in the USA and has no region or no FIPS code of its own.
    typer.BadParameter
        If a US city's code is not 1 to 7 ASCII digits.

    Examples
    --------
    >>> resolve_fips_code("australia", "australia", "1")
    '0000000'
    >>> resolve_fips_code("usa", "arizona", "423620")
    '0423620'
    >>> resolve_fips_code("united states", "new mexico", "3570670")
    '3570670'
    """
    if not utils.is_usa(country):
        return DEFAULT_CITY_FIPS_CODE
    fips_code = normalize_fips_code(fips_code)
    if not region or fips_code == DEFAULT_CITY_FIPS_CODE:
        raise ValueError("`state` and `fips_code` are required for US cities")
    return fips_code


def configure_logging(verbosity: int) -> None:
    """Send the log records to stderr, from the level that ``-v`` flags ask for.

    It replaces every handler of the logger, and sets ``log_level``, which the
    other modules must read as ``common.log_level`` when they run: importing the
    name itself would keep its first value.

    Parameters
    ----------
    verbosity
        Number of ``-v`` flags given on the command line.
    """
    global log_level  # noqa: PLW0603
    # Remove any predefined logger.
    logger.remove()

    # The log level gets adjusted by adding/removing `-v` flags:
    #   None    : Initial log level is WARNING.
    #   -v      : INFO
    #   -vv     : DEBUG
    #   -vvv    : TRACE
    initial_log_level = logging.WARNING
    log_level = max(initial_log_level - verbosity * 10, 0)

    # Add the logger, on stderr so that logs never mix with a command's output.
    logger.add(
        RichHandler(
            console=Console(stderr=True),
            markup=True,
            rich_tracebacks=True,
            tracebacks_show_locals=True,
            log_time_format="[%X]",
            locals_max_string=0,
            locals_max_length=0,
        ),
        format="{message}",
        level=log_level,
        colorize=True,
    )


def run_app(app: Callable[[], object]) -> None:
    """Run a console script, showing an error's stack trace only when debugging.

    Below the DEBUG log level (fewer than two ``-v`` flags), an unexpected
    exception is logged on stderr as a single error, with a hint to rerun with
    ``-vv``, and the script exits with 1. At DEBUG or TRACE, the exception
    propagates and Typer prints its full stack trace, exiting with 1 as well.

    Parameters
    ----------
    app
        Callable that parses the command line and runs it, such as a Typer app.

    Raises
    ------
    SystemExit
        When the command ends, with its exit code, or with 1 after an error.

    Examples
    --------
    >>> run_app(lambda: print("done"))
    done
    """
    # An error raised before the options are parsed is reported like the others,
    # whatever the level that a previous call left.
    configure_logging(0)
    try:
        app()
    except Exception as e:
        if log_level <= logging.DEBUG:
            raise
        # The handler reads Rich markup: print the message literally.
        message = escape(str(e))
        error = f"{type(e).__name__}: {message}" if message else type(e).__name__
        logger.error(f"{error}\nRun again with -vv to see the stack trace.")
        raise SystemExit(1) from None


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
Country = Annotated[str, typer.Argument()]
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
    typer.Argument(help="US city FIPS code", callback=normalize_fips_code),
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
    typer.Argument(help="world region (e.g., state, province, community, etc...)"),
]
Retries = Annotated[
    int, typer.Option(min=0, help="number of times to retry downloading files")
]
SpeedLimit = Annotated[
    int | None,
    typer.Option(min=1, help="override the city default speed limit (in mph)"),
]
State = Annotated[str | None, typer.Argument(help="US state")]
Verbose = Annotated[
    int | None,
    typer.Option(
        "--verbose",
        "-v",
        help="Set logger's verbosity.",
        count=True,
        callback=configure_logging,
        # Set the level before the other options run, such as `--version`.
        is_eager=True,
    ),
]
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
