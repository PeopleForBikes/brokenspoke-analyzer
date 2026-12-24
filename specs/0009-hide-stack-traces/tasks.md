# Implementation Plan: Hide Stack Traces in the Console Scripts

## Overview

The shared code moves first, with `bna` as its only user, so that the existing
tests prove that nothing changed. Each other member then adopts it in a task of
its own, with its tests. No task needs a person, a database, Docker or
credentials.

Issue:
[#1383](https://github.com/PeopleForBikes/brokenspoke-analyzer/issues/1383)

## Tasks

- [x] 1. Share the logger setup and the error handling of `bna`
  - [x] 1.1 Move the code
    - In `packages/cli/src/bna/cli/common.py`, add `log_level`,
      `configure_logging`, `run_app` and `Verbose`, as in `design.md`, with full
      docstrings.
    - In `packages/cli/src/bna/cli/root.py`, remove `log_level` and
      `_verbose_callback`, use `common.Verbose` in the callback, and make
      `main()` call `common.run_app(app)`.
    - In `packages/cli/src/bna/cli/run_with.py`, remove `verbose` and use
      `common.log_level` for `capture_output`.
    - In `packages/cache-warmer/src/bna/cache_warmer/main.py` and
      `packages/batch/src/bna/batch/main.py`, replace each
      `root._verbose_callback(0)` with `common.configure_logging(0)` and remove
      the import of `root`, so that both still work after this task. Tasks 2 and
      3 remove these calls.
    - _Requirements: 2.2, 3.1, 3.2, 3.3_
  - [x] 1.2 Test the shared code
    - Run `packages/cli/tests/test_root.py` and
      `packages/cli/tests/test_run_with.py`, which must pass unmodified.
    - In `packages/cli/tests/test_common.py`, test that `configure_logging` sets
      `common.log_level` to 30, 20, 10, 0 and 0 for 0 to 4 flags, and that
      `run_app` turns an error raised before any option is parsed into one line
      on stderr with exit code 1, even after a call to `configure_logging(2)`.
    - _Requirements: 1.1, 1.3, 1.4, 1.5, 1.6, 2.2, 3.1_

- [x] 2. Adopt it in `bna-cache-warmer`
  - [x] 2.1 Change the command line
    - In `packages/cache-warmer/src/bna/cache_warmer/main.py`, add the `verbose`
      parameter to the callback, remove the calls to
      `common.configure_logging(0)`, replace the body and the docstring of
      `main()`, and call `main()` in the `__main__` block.
    - In `packages/cache-warmer/pyproject.toml`, point the console script to
      `bna.cache_warmer.main:main`, then run `uv sync --all-extras --dev`.
    - _Requirements: 1.1, 1.2, 1.3, 2.1, 2.2, 5.1, 5.2, 5.3_
  - [x] 2.2 Test it in `packages/cache-warmer/tests/test_main.py`
    - `main.main()` with `local`, `_run_downloads` raising an error: one line on
      stderr, nothing on stdout and exit code 1 for no flag and `-v`; the error
      propagates for `-vv` and `-vvv`.
    - `main.main()` without arguments prints the help and does not call
      `_run_downloads`.
    - `--verbose` is among the options of the app, and an unknown subcommand
      exits with 2.
    - _Requirements: 1.1, 1.2, 1.3, 1.6, 2.1, 3.3, 5.1, 5.2_

- [x] 3. Adopt it in `bna-batch`
  - [x] 3.1 Change the command line
    - In `packages/batch/src/bna/batch/main.py`, add the `verbose` parameter,
      remove the call to `common.configure_logging(0)`, make `app()` call
      `common.run_app`, and describe `-v`, `--verbose` in the module docstring.
    - _Requirements: 1.1, 1.2, 1.3, 2.1, 2.2, 2.3, 6.2_
  - [x] 3.2 Test it in `packages/batch/tests/test_main.py`
    - `main.app()` with `compose` raising an error: the same cases as task 2.2.
    - `run_with.compose` itself, with `run_with.subprocess.run` replaced by a
      function that records its arguments and raises
      `subprocess.CalledProcessError`: `capture_output` is `True` without a flag
      and `False` with `-v`.
    - Add `--verbose` to `test_command_exposes_the_options`.
    - _Requirements: 1.1, 1.2, 1.3, 1.6, 2.1, 2.3, 3.4_

- [x] 4. Checkpoint - the scripts that hide the stack trace
  - Run `uv run pytest packages/cli packages/cache-warmer packages/batch`.
  - Prove that the new tests guard the change: write `typer.run(main)` back in
    `app()` of `packages/batch/src/bna/batch/main.py`, check that the one-line
    error tests of the batch fail, then put `common.run_app` back.
  - Run the batch and cache warmer commands of the Testing Strategy of
    `design.md` in a temporary folder, without a flag and with `-vv`, and
    compare with Requirement 1.
  - _Requirements: 1.1, 1.2, 1.3, 1.6_

- [x] 5. Add the verbosity to `bna-bench`
  - [x] 5.1 Change the command line
    - In `packages/bench/src/bna/bench/main.py`, add the `verbose` parameter to
      the callback, call `load_env_file()` there instead of in `main()`, and
      update the docstring of `main()`.
    - _Requirements: 2.1, 2.2, 4.1, 4.3, 4.4, 4.5, 4.6_
  - [x] 5.2 Test it in `packages/bench/tests/test_main.py`
    - Add the autouse fixture that `design.md` describes.
    - Run `test_unexpected_exception_exits_2` without a flag and with `-vv`, and
      add the case where `load_env_file` raises an error.
    - `--help` and `--version` do not call `load_env_file`; a subcommand does.
    - `-v` sets `common.log_level` to `logging.INFO`.
    - The existing tests of the `.env` file must pass unmodified.
    - _Requirements: 2.1, 2.2, 3.2, 4.1, 4.2, 4.3, 4.4, 4.5_

- [x] 6. Update the changelog
  - In the `Unreleased` section of `CHANGELOG.md`, add under **Added** the
    `-v/--verbose` option of the three scripts, and under **Changed** the
    one-line error of `bna-cache-warmer` and `bna-batch`, with the advice to
    pass `-vv` in unattended runs, and the replacement of
    `bna.cache_warmer.main.main()` by `bna-cache-warmer local`.
  - Link the entries to the issue, as
    `[#1383]: https://github.com/PeopleForBikes/brokenspoke-analyzer/issues/1383`,
    since the number of the pull request is not known yet.
  - _Requirements: 6.1_

- [x] 7. Checkpoint - the whole workspace
  - Run `just ci`.
  - Run the bench command of the Testing Strategy of `design.md`, without a flag
    and with `-vv`: both print the stack trace and exit with 2.
  - `git grep -n "_verbose_callback" packages` finds nothing.
  - _Requirements: 3.1, 3.2, 3.3, 4.1, 4.2, 5.3_

## Notes

- Do not edit `CLAUDE.md`, `AGENTS.md` (a link to it), `.env` or a workflow: no
  task needs it, and it would stop an autonomous run.
- Do not edit `uv.lock` or `specs/0008-bna-bench/`.
- New function names take no leading underscore.
- `bna.cli.run` has a module variable `verbose` that nothing reads. Leave it: it
  is not part of this feature.
