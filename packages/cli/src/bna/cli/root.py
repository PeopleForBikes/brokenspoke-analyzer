"""Define the top-level commands."""

import logging
from typing import Annotated

import typer
lazy from loguru import logger
lazy from rich.console import Console
lazy from rich.logging import RichHandler
lazy from rich.markup import escape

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
log_level = logging.WARNING


def _verbose_callback(value: int) -> None:
    """Configure the logger and the verbosity of the subcommands."""
    global log_level  # noqa: PLW0603
    # Remove any predefined logger.
    logger.remove()

    # The log level gets adjusted by adding/removing `-v` flags:
    #   None    : Initial log level is WARNING.
    #   -v      : INFO
    #   -vv     : DEBUG
    #   -vvv    : TRACE
    initial_log_level = logging.WARNING
    log_level = max(initial_log_level - value * 10, 0)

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

    # Set when the option is parsed, so that the subcommands read it at run time.
    run_with.verbose = value > 0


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


def main() -> None:
    """
    Run ``bna``, showing the stack trace of an error only when debugging.

    Below the DEBUG log level (fewer than two ``-v`` flags), an unexpected
    exception is logged on stderr as a single error, with a hint to rerun with
    ``-vv``, and the command exits with 1. At DEBUG or TRACE, the exception propagates
    and Typer prints its full stack trace, exiting with 1 as well.

    Raises
    ------
    SystemExit
        When the command ends, with its exit code, or with 1 after an error.
    """
    try:
        app()
    except Exception as e:
        if log_level <= logging.DEBUG:
            raise
        message = escape(str(e))
        error = f"{type(e).__name__}: {message}" if message else type(e).__name__
        logger.error(f"{error}\nRun again with -vv to see the stack trace.")
        raise SystemExit(1) from None
