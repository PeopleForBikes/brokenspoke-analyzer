# Design Document: Hide Stack Traces in the Console Scripts

## Overview

The error handling and the logger setup that #1382 put in `bna.cli.root` move to
`bna.cli.common`, next to `version_callback`, where the other members can use
them: `configure_logging`, the `Verbose` option type, and `run_app`, which runs
a command line and turns an unexpected error into one line.

`bna`, `bna-cache-warmer` and `bna-batch` run through `run_app`. `bna-bench`
only takes the `Verbose` option: it keeps its own `main()`, which prints the
stack trace of a crash and exits with 2.

The whole change was prototyped on `main` at `1a51655`: the 436 existing tests
of the four members passed unmodified, as did ruff, ty and the docs build. The
behaviors marked "checked" below were observed on that prototype.

### Decisions

These settle the three questions of the stop comment on #1383:

| Question                             | Decision                                                                                                                                               |
| :----------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------- |
| Should `bna-bench` hide the trace?   | No. The design of `specs/0008-bna-bench` stands, and so does its test.                                                                                 |
| What does `-v` do in `bna-bench`?    | What it does in `bna`: it sets the level of the shared logger. `.env` is loaded in the app callback, after `-v` is parsed.                             |
| What becomes of the warmer's `main`? | It is replaced by the entry point. `bna-cache-warmer local` does what it did, nothing in the repository calls it, and the next release is a major one. |

## Architecture

```text
bna               → bna.cli.root:main ─────────┐
bna-cache-warmer  → bna.cache_warmer.main:main ┼→ common.run_app(app) → Typer app
bna-batch         → bna.batch.main:app ────────┘        │                 │
                                                        │   Verbose option callback
bna-bench         → bna.bench.main:main → Typer app     │                 │
                      │                       │         ▼                 ▼
                      │                       └──→ common.configure_logging
                      └ crash: sys.excepthook, exit 2     (sets common.log_level)
```

## Components and Interfaces

### `packages/cli/src/bna/cli/common.py`

New imports: `logging`, `loguru.logger`, `rich.console.Console`,
`rich.logging.RichHandler` and `rich.markup.escape`. `bna-cli` already depends
on `loguru` and `rich`. The names below have no leading underscore.

```python
# Level of the logger, set by `configure_logging`.
log_level = logging.WARNING


def configure_logging(verbosity: int) -> None:
    """Send the log records to stderr, from the level that ``-v`` flags ask for."""
    global log_level  # noqa: PLW0603
    log_level = max(logging.WARNING - verbosity * 10, 0)
    logger.remove()
    logger.add(RichHandler(...), format="{message}", level=log_level, colorize=True)


def run_app(app: Callable[[], object]) -> None:
    """Run a console script, showing an error's stack trace only when debugging."""
    configure_logging(0)
    try:
        app()
    except Exception as e:
        if log_level <= logging.DEBUG:
            raise
        message = escape(str(e))
        error = f"{type(e).__name__}: {message}" if message else type(e).__name__
        logger.error(f"{error}\nRun again with -vv to see the stack trace.")
        raise SystemExit(1) from None


Verbose = Annotated[
    int | None,
    typer.Option(
        "--verbose",
        "-v",
        help="Set logger's verbosity.",
        count=True,
        callback=configure_logging,
        is_eager=True,
    ),
]
```

- `configure_logging` is `root._verbose_callback` without its last line, with
  the same `RichHandler` arguments and the comments on the levels and on stderr.
- `run_app` is the body of `root.main`. It calls `configure_logging(0)` first,
  so that an error raised before the option is parsed is formatted like the
  others, and so that a second call in one process does not inherit a level.
- `Verbose` is eager, so that `-vv --version` sets the level before the version
  is looked up. Click runs eager callbacks in the order of the command line.
- `run_app` takes a callable, not a `typer.Typer`, because `bna-batch` runs
  through `typer.run`.
- The other modules read `common.log_level` through the module, when they run.
  Never import the name itself: it would keep its first value.
- `Verbose` goes in its alphabetical place among the option types. Its callback
  must be defined above it.

### `packages/cli/src/bna/cli/root.py`

- Remove `log_level`, `_verbose_callback` and the imports they leave unused.
- The callback takes `verbose: common.Verbose = 0,  # noqa: ARG001`.
- `main()` keeps its docstring, and its body becomes `common.run_app(app)`.
  `app` is looked up when `main` runs, which the existing tests rely on.

### `packages/cli/src/bna/cli/run_with.py`

Remove the module variable `verbose`, which only `bna` set. `compose` passes
`capture_output=common.log_level >= logging.WARNING` instead, so that `-v` also
works in `bna-batch`, which calls `compose` directly.

### `packages/cache-warmer/src/bna/cache_warmer/main.py`

- The app callback takes `verbose: common.Verbose = 0`.
- `local` and `s3` no longer configure the logger. The import of `root` goes.
- `main()` becomes the entry point: `common.run_app(app)`. The
  `if __name__ == "__main__":` block calls `main()`.
- In `packages/cache-warmer/pyproject.toml`, the console script becomes
  `bna-cache-warmer = "bna.cache_warmer.main:main"`.

### `packages/batch/src/bna/batch/main.py`

- `main` takes `verbose: common.Verbose = 0,  # noqa: ARG001`, as its last
  parameter, and no longer configures the logger. The import of `root` goes.
- `app()` becomes `common.run_app(functools.partial(typer.run, main))`. The
  console script stays `bna.batch.main:app`, and `main` stays the command, which
  the tests build their app from.
- The module docstring lists `-v`, `--verbose` with the other options.

### `packages/bench/src/bna/bench/main.py`

- The callback takes `verbose: common.Verbose = 0` and calls `load_env_file()`,
  its only statement. With a body, ruff reports both parameters as unused: each
  needs `# noqa: ARG001`.
- `main()` no longer calls `load_env_file()`. The rest of it does not change,
  and its docstring says where the file is loaded.

Typer runs the callback of the app after its own options are parsed, and before
it parses the subcommand, which is when `DATABASE_URL` is read (checked). So the
file still fills `DATABASE_URL` for `run`. `--help` and `--version` exit before
the callback runs, so they no longer load the file (checked).

## Data Models

None. The only state is `common.log_level`, an `int` of the `logging` module:
30, 20, 10 or 0 for 0, 1, 2 or at least 3 flags.

## Correctness Properties

1. In the three scripts that use `run_app`, the stack trace is printed if and
   only if `common.log_level <= logging.DEBUG`.
2. An unexpected error exits with 1 in those three scripts, and with 2 in
   `bna-bench`, so that a crash of the bench never reads as "differs".
3. `run_app` only catches `Exception`: `SystemExit`, which Typer raises for
   every normal exit and usage error, and `KeyboardInterrupt` pass through.
4. Log records and errors go to standard error only, so that the report of
   `bna-bench` can still be piped.
5. The library does not import the CLI, and `common` does not import `root` nor
   any other command module.

## Error Handling

| Error                                       | `bna`, `bna-cache-warmer`, `bna-batch`  | `bna-bench`                   |
| :------------------------------------------ | :-------------------------------------- | :---------------------------- |
| Unexpected error, fewer than two `-v` flags | One line and the hint on stderr, exit 1 | Stack trace on stderr, exit 2 |
| Unexpected error, two or more `-v` flags    | Stack trace on stderr, exit 1           | Stack trace on stderr, exit 2 |
| Error that the command expects              | As today                                | `Error: …` on stderr, exit 2  |
| Usage error                                 | Typer's message, exit 2                 | Typer's message, exit 2       |
| `.env` that cannot be read or decoded       | Not loaded by these scripts             | Warning, the command runs     |

`escape` is needed because the handler reads Rich markup: without it, a message
such as `[/x]` makes the handler itself fail.

## Integration

- **`CLAUDE.md` is not changed by this feature.** What it says stays true.
  Agents may not edit it in an autonomous run, so a maintainer can mention the
  new option there later, outside this specification.
- **Acceptance checks.** The `bna-bench` commands in `CLAUDE.md` need no `-vv`,
  since the bench always prints its stack trace.
- **Specifications.** `specs/0008-bna-bench` is frozen, and stays as it is.

## Testing Strategy

Unit tests go in each member's `tests/test_main.py`, or in
`packages/cli/tests/test_common.py`.

- **`bna`**: the tests of `packages/cli/tests/test_root.py` and
  `test_run_with.py` must pass unmodified. They are the proof that `bna` did not
  change.
- **Whole scripts**: call `main.main()` (cache warmer, bench) or `main.app()`
  (batch) with `sys.argv` patched, as `run_main` does in `test_root.py`.
  `CliRunner` bypasses `run_app`, so it cannot test the one-line error.
- **Short messages**: the handler wraps at the width of the terminal, so a test
  that looks for a whole message must raise a short one.
- **Colors**: Typer colors its stack traces on CI. Pass the output through
  `click.unstyle` before looking for text in one, as
  `packages/bench/tests/test_main.py` does (`specs/0008-bna-bench/findings.md`).
- **The repository's `.env`**: once the callback loads it, every `CliRunner`
  test of the bench does too, and `DATABASE_URL` leaks into the test process
  (checked). An autouse fixture in `packages/bench/tests/test_main.py` must
  restore `os.environ` and move to `tmp_path`, which is outside any repository.
  The `env_repo` fixture then moves to its own repository, as today.

These commands trigger real unexpected errors without a network, a database or
Docker (checked):

```sh
# KeyError in the batch.
printf 'country,region\nusa,x\n' > cities.csv
uv run bna-batch cities.csv

# FileExistsError in the cache warmer: the home directory is a file.
touch not-a-folder
env HOME="$PWD/not-a-folder" XDG_CACHE_HOME="$PWD/not-a-folder" \
  .venv/bin/bna-cache-warmer local

# UnicodeEncodeError in the bench, comparing any folder that holds a CSV file.
env PYTHONIOENCODING=ascii uv run bna-bench compare results results
```

For Requirement 2.3, an executable named `docker`, first in the `PATH`, that
prints a line and exits with 1 on `compose up`, and exits with 0 otherwise,
replaces Docker.

## Deployment Considerations

- **Unattended runs** of `bna-cache-warmer` or `bna-batch` lose the stack trace
  of a failure from their logs unless they pass `-vv`. No workflow of this
  repository runs either one. The changelog says it.
- `-v` goes before the subcommand (`bna-cache-warmer -vv local`), as in `bna`.
- Python code that called `bna.cache_warmer.main.main()` to warm the cache must
  run `bna-cache-warmer local` instead.

## Dependencies

No new dependency, and no change to `uv.lock`. #1382, on which this builds, is
merged.
