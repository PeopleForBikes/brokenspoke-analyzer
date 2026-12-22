"""Define the top-level commands."""

import logging
from typing import Annotated

import typer
from loguru import logger
from rich.logging import RichHandler

from bna.cli import (
    cache,
    common,
    compute,
    configure,
    export,
    importer,
    prepare,
    run,
    run_with,
)

# Create the CLI app.
app = typer.Typer(no_args_is_help=True, help="Run a BNA analysis.")
verbose = False


def _verbose_callback(value: int) -> None:
    """Configure the logger."""
    global verbose  # noqa: PLW0603
    # Remove any predefined logger.
    logger.remove()

    # The log level gets adjusted by adding/removing `-v` flags:
    #   None    : Initial log level is WARNING.
    #   -v      : INFO
    #   -vv     : DEBUG
    #   -vvv    : TRACE
    initial_log_level = logging.WARNING
    log_level = max(initial_log_level - value * 10, 0)

    # Add the logger.
    logger.add(
        RichHandler(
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

    verbose = value > 0


@app.callback()
def callback(
    version: Annotated[  # noqa: ARG001
        bool | None,
        typer.Option(
            "--version",
            help="Show the application's version and exit.",
            callback=common.version_callback("bna-cli"),
        ),
    ] = None,
    verbose: Annotated[  # noqa: ARG001
        int | None,
        typer.Option(
            "--verbose",
            "-v",
            help="Set logger's verbosity.",
            count=True,
            callback=_verbose_callback,
        ),
    ] = 0,
) -> None:
    """Define callback to configure global flags."""
    return


# Register the sub-commands.
app.add_typer(cache.app, name="cache", help="Manage bna's cache.")
app.add_typer(compute.app, help="Compute the analysis results.")
app.add_typer(
    configure.app,
    name="configure",
    help="Configure a database for an analysis.",
)
app.add_typer(export.app, name="export", help="Export tables from database.")
app.add_typer(importer.app, name="import", help="Import files into database.")
app.add_typer(prepare.app, help="Prepare files needed for an analysis.")
app.add_typer(run.app, help="Run a full analysis.")
app.add_typer(run_with.app, name="run-with", help="Run an analysis in different ways.")

# Make shared options accessible to appropriate subcommands.
run_with.verbose = verbose  # ty:ignore[invalid-assignment]
