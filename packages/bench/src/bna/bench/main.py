"""
Compare a branch of the BNA analyzer against a baseline.

From the root of this repository run:

```bash
uv run bna-bench --help
```
"""

import pathlib
import sys
from typing import Annotated

import typer
lazy import dotenv

from bna.bench import (
    display,
    report,
    rules,
    runner,
)
from bna.cli import common
lazy from bna.bench import compare as comparator
lazy from bna.bench import (
    trees,
    workdir,
)
lazy from bna.lib import file_utils

app = typer.Typer(no_args_is_help=True)


@app.callback()
def callback(
    version: Annotated[  # noqa: ARG001
        bool | None,
        typer.Option(
            "--version",
            help="Show the application's version and exit.",
            callback=common.version_callback("bna-bench"),
            is_eager=True,
        ),
    ] = None,
    verbose: common.Verbose = 0,  # noqa: ARG001
) -> None:
    """Compare a branch of the BNA analyzer against a baseline."""
    # Typer parses the subcommand after this, so the file can set `DATABASE_URL`.
    load_env_file()


Tolerance = Annotated[
    float,
    typer.Option(
        min=0.0,
        help="Two numbers closer than this, relatively or absolutely, are equal.",
    ),
]


ReportFormat = Annotated[
    display.Format,
    typer.Option(
        "--format",
        case_sensitive=False,
        help="How to print the report: rendered when standard output is a "
        "terminal and Markdown otherwise (auto), or always rendered (rich) or "
        "always Markdown (markdown), for a viewer such as mdcat.",
    ),
]


def fail(message: str) -> typer.Exit:
    """
    Print an error and return the exit to raise, with code 2.

    Parameters:
        message: the error.

    Returns:
        The exit to raise.
    """
    typer.secho(f"Error: {message}", err=True, fg=typer.colors.RED)
    return typer.Exit(2)


def describe(error: OSError) -> str:
    """
    Describe a file system error: the file, if known, and the reason.

    Parameters:
        error: the error.

    Returns:
        The description.

    Examples:
        >>> describe(PermissionError(13, "Permission denied", "/readonly"))
        '/readonly: Permission denied'
        >>> describe(OSError("disk full"))
        'disk full'
    """
    reason = error.strerror or str(error)
    return f"{error.filename}: {reason}" if error.filename else reason


def load_env_file() -> pathlib.Path | None:
    """
    Load the ``.env`` file at the root of the repository, if there is one.

    Its variables fill the environment without replacing the ones already set,
    so an exported ``DATABASE_URL`` (or ``--database-url``) still wins. They
    also reach the ``bna`` commands that ``bna-bench`` starts. Nothing is loaded
    outside a git repository. A file that cannot be read or decoded is skipped
    with a warning, since most commands do not need it.

    Returns:
        The file loaded, or ``None`` when there is none or it cannot be loaded.
    """
    try:
        env_file = trees.repo_root() / ".env"
    except trees.TreeError:
        return None
    if not env_file.is_file():
        return None
    try:
        dotenv.load_dotenv(env_file, override=False)
    except (OSError, UnicodeDecodeError) as e:
        reason = describe(e) if isinstance(e, OSError) else str(e)
        typer.secho(
            f"Warning: {env_file} is not loaded: {reason}", err=True, fg="yellow"
        )
        return None
    return env_file


def main() -> None:
    """
    Run ``bna-bench``.

    The app's callback loads the repository's ``.env`` file (see
    ``load_env_file``) before a subcommand runs. An unexpected exception still
    prints its traceback, whatever the verbosity, but exits with 2 (error)
    rather than Python's 1, which ``bna-bench`` uses for "differs".
    """
    try:
        app()
    except Exception as e:  # noqa: BLE001
        sys.excepthook(type(e), e, e.__traceback__)
        raise SystemExit(2) from None


@app.command()
def compare(
    baseline_dir: Annotated[
        pathlib.Path, typer.Argument(help="Export folder of the baseline.")
    ],
    candidate_dir: Annotated[
        pathlib.Path, typer.Argument(help="Export folder of the candidate.")
    ],
    tolerance: Tolerance = rules.DEFAULT_TOLERANCE,
    json_path: Annotated[
        pathlib.Path | None,
        typer.Option("--json", help="Also write the report as JSON to this file."),
    ] = None,
    report_format: ReportFormat = display.Format.AUTO,
) -> None:
    """
    Compare two export folders, and exit with 0 (same), 1 (differs) or 2 (error).

    Rows are matched by their natural key, set-like arrays regardless of their
    order, and numbers within the tolerance; random identifiers are ignored.
    """
    for folder in (baseline_dir, candidate_dir):
        if not folder.is_dir():
            raise fail(f"{folder} does not exist or is not a directory")
    try:
        result = comparator.compare_folders(baseline_dir, candidate_dir, tolerance)
    except OSError as e:
        raise fail(f"cannot compare the folders: {describe(e)}") from e
    value = report.CompareReport(
        baseline=str(baseline_dir),
        candidate=str(candidate_dir),
        tolerance=tolerance,
        result=result,
    )
    if not value.result.files:
        raise fail(
            f"neither {baseline_dir} nor {candidate_dir} holds a CSV or GeoJSON "
            "file to compare"
        )
    display.print_report(report.render_markdown(value), report_format)
    if json_path is not None:
        try:
            json_path.write_text(report.to_json(value), encoding="utf-8")
        except OSError as e:
            raise fail(f"{json_path}: cannot be written: {e.strerror}") from e
    raise typer.Exit(report.exit_code(value))


WorkDir = Annotated[
    pathlib.Path | None,
    typer.Option(
        file_okay=False,
        resolve_path=True,
        help="Folder of the trees, runs and prepared inputs (default: the "
        "bna-bench folder of the user cache directory).",
        show_default=False,
    ),
]


def progress(message: str) -> None:
    """
    Print a progress message on standard error.

    Parameters:
        message: the message.
    """
    typer.secho(message, err=True, fg=typer.colors.GREEN)


@app.command()
def run(
    candidate: Annotated[
        str, typer.Argument(help="Ref to compare: a branch, tag or commit.")
    ],
    country: Annotated[
        str | None, typer.Argument(help="Country of the one city to compare.")
    ] = None,
    city: Annotated[str | None, typer.Argument(help="City to compare.")] = None,
    region: Annotated[
        str | None,
        typer.Argument(help="World region (state, province…); the country if empty."),
    ] = None,
    fips_code: Annotated[
        str | None, typer.Argument(help="US city FIPS code; 0 for non-US cities.")
    ] = None,
    baseline: Annotated[
        str, typer.Option(help="Ref to compare against; must be an ancestor.")
    ] = "main",
    cities_file: Annotated[
        pathlib.Path | None,
        typer.Option(
            "--cities",
            dir_okay=False,
            help="CSV file of cities (country, region, city, fips_code), such as "
            "integration/e2e-cities-XS.csv; instead of one city.",
        ),
    ] = None,
    runs: Annotated[
        int,
        typer.Option(
            min=1,
            help="Timed runs per ref and per order, after one warm-up; "
            "1 compares the results only.",
        ),
    ] = 1,
    *,
    full_pipeline: Annotated[
        bool,
        typer.Option(
            "--full-pipeline",
            help="Time import, compute and export instead of compute only.",
        ),
    ] = False,
    tolerance: Tolerance = rules.DEFAULT_TOLERANCE,
    lodes_year: common.LODESYear = None,
    worldpop_year: Annotated[
        int | None, typer.Option(help="Year to use to retrieve WorldPop data.")
    ] = None,
    with_parts: common.ComputeParts = None,
    db_cores: Annotated[
        int, typer.Option(min=1, help="Cores to configure the database for.")
    ] = 4,
    db_memory: Annotated[
        int, typer.Option(min=1, help="Memory to configure the database for, in MB.")
    ] = 4096,
    work_dir: WorkDir = None,
    database_url: Annotated[
        str | None,
        typer.Option(
            envvar="DATABASE_URL",
            help="Database URL; start one with `just compose-up`. Also read "
            "from the .env file at the root of the repository.",
            show_default=False,
        ),
    ] = None,
    report_format: ReportFormat = display.Format.AUTO,
) -> None:
    """
    Run a ref and its baseline on the same inputs, and compare their results.

    Each ref runs from its own git worktree of the local repository (nothing is
    fetched), against the database of DATABASE_URL (exported, or read from the
    repository's .env file), which is reset before each analysis: run one bench
    at a time per database. Exits with 0 (same), 1 (differs) or 2 (error or
    failure).
    """
    request = runner.Request(
        candidate=candidate,
        baseline=baseline,
        country=country,
        city=city,
        region=region,
        fips_code=fips_code,
        cities_file=cities_file,
        runs=runs,
        full_pipeline=full_pipeline,
        tolerance=tolerance,
        lodes_year=lodes_year,
        worldpop_year=worldpop_year,
        with_parts=tuple(str(p) for p in with_parts or ()),
        db_cores=db_cores,
        db_memory=db_memory,
        work_dir=work_dir,
        database_url=database_url,
    )
    try:
        plan = runner.preflight(request)
        if plan.timer is not None and plan.timer.warning:
            typer.secho(f"Warning: {plan.timer.warning}", err=True, fg="yellow")
        value = runner.execute(plan, progress)
    except runner.BenchErrors as e:
        raise fail(str(e)) from e
    except OSError as e:
        raise fail(describe(e)) from e
    display.print_report(report.render_markdown(value), report_format)
    raise typer.Exit(report.exit_code(value))


@app.command()
def clean(
    work_dir: WorkDir = None,
    *,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", "-n", help="Report what would be removed."),
    ] = False,
    quiet: Annotated[
        bool,
        typer.Option("--quiet", "-q", help="Print no report."),
    ] = False,
) -> None:
    """Remove the trees, runs and prepared inputs of the work directory."""
    folder = work_dir or workdir.default_work_dir()
    progress(f"Cleaning {folder}...")
    try:
        trees.check_work_dir(folder)
        if folder.exists():
            preview = file_utils.delete_folder_contents_safe(
                folder, include_hidden=True, dry_run=True
            )
            item_count, space_gb = preview.total_item_count, preview.space_gb
        else:
            item_count, space_gb = 0, 0.0
        if not dry_run:
            trees.clean(folder, trees.repo_root())
    except trees.TreeError as e:
        raise fail(str(e)) from e
    except OSError as e:
        raise fail(describe(e)) from e
    if not quiet:
        common.echo_cleaning_report(
            item_count, space_gb, dry_run=dry_run, include_hidden=True
        )
