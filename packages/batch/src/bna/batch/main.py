"""
Wraps the bna run-with command to process a batch of cities from a CSV file.

From the root of this repository run:
```bash
uv run bna-batch --help
```
## Usage

```bash
bna-batch [OPTIONS] [BATCH_FILE]
```

### options

- `batch_file` _batch-file_

    - CSV file containing the cities to process.

      Defaults to `./cities.csv`.

- `--export-dir` _export_dir_

    - Directory where to export the results

      Defaults to `./results`.

- `--lodes-year` _lodes-year_

    - Year to use to retrieve US job data.

      Defaults to auto-detect.

- `--with-parts` _parts_

  - Parts of the analysis to compute.

    Valid values are: `features`, `stress`, `connectivity`, and `measure`. This
    option can be repeated if multiple parts are needed.

    Defaults to `measure`.

- `-v`, `--verbose`

  - Show more log records: `-v` for INFO, `-vv` for DEBUG and `-vvv` for TRACE.

    `-v` also shows the output of `docker compose up`, and `-vv` the stack trace
    of an unexpected error, which is one line otherwise.

    Defaults to warnings and errors only.

- `--version`

  - Show the application's version and exit.

### Batch file format

`cities.csv`:
```csv
country,region,city,fips_code
"united states","new mexico","santa rosa",3570670
"united states",massachusetts,provincetown,2555535
```
"""

import csv
import functools
import os
import pathlib
from typing import Annotated

import typer

from bna.cli import (
    common,
    run_with,
)
from bna.lib import (
    constant,
)

BatchFile = Annotated[
    pathlib.Path,
    typer.Argument(
        dir_okay=False,
        exists=True,
        file_okay=True,
        help="CSV file containing the cities to process",
        readable=True,
        resolve_path=True,
    ),
]


def main(
    batch_file: BatchFile = pathlib.Path("cities.csv"),
    export_dir: common.ExportDirOpt = common.DEFAULT_EXPORT_DIR,
    lodes_year: common.LODESYear = None,
    with_parts: common.ComputeParts = None,
    worldpop_year: common.WorldPopYear = common.DEFAULT_WORLDPOP_YEAR,
    version: Annotated[  # noqa: ARG001
        bool | None,
        typer.Option(
            "--version",
            help="Show the application's version and exit.",
            callback=common.version_callback("bna-batch"),
            is_eager=True,
        ),
    ] = None,
    verbose: common.Verbose = 0,  # noqa: ARG001
) -> None:
    """Process a batch of cities."""
    # Enable experimental features.
    os.environ["BNA_EXPERIMENTAL"] = "1"

    # Enable cache.
    os.environ["BNA_CACHING_STRATEGY"] = "USER_CACHE"

    if not with_parts:
        with_parts = [constant.ComputePart.MEASURE]

    # Read the CSV file.
    with batch_file.open() as f:
        reader = csv.DictReader(f)

        # Process each entry.
        for row in reader:
            country = row["country"]
            city = row["city"]
            # Check the FIPS code before the region defaults to the country, so
            # that a US city without a state is refused, as by `bna run`.
            fips_code = common.resolve_fips_code(
                country, row.get("region"), row["fips_code"]
            )
            region = row.get("region") or country

            # Run the analysis.
            run_with.compose(
                city=city,
                country=country,
                export_dir=export_dir,
                fips_code=fips_code,
                lodes_year=lodes_year,
                region=region,
                with_parts=with_parts,
                worldpop_year=worldpop_year,
            )


def app() -> None:
    """
    Run ``bna-batch``, showing an error's stack trace only when debugging.

    See ``common.run_app``.

    Raises
    ------
    SystemExit
        When the command ends, with its exit code, or with 1 after an error.
    """
    common.run_app(functools.partial(typer.run, main))


if __name__ == "__main__":
    app()
