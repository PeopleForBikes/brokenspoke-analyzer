"""Define the top-level commands."""

from typing import Annotated

import typer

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
    verbose: common.Verbose = 0,  # noqa: ARG001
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
    common.run_app(app)
