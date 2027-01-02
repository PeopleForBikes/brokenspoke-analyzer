# Implementation Plan: Independent Frontends

## Overview

The work is two stacked pull requests, each leaving `main` working:

1. **Tasks 1 to 5**: move the city rules to `bna-lib`, create `bna-frontend`
   with the rest of `bna.cli.common`, and move the four frontends to them.
   `bna-bench` and `bna-cache-warmer` become independent.
2. **Tasks 6 to 11**: move the code that runs a full analysis, which frees
   `bna-batch`, then add the guard and the documentation.

Issue:
[#1450](https://github.com/PeopleForBikes/brokenspoke-analyzer/issues/1450)

## Tasks

- [ ] 1. Check the starting point
  - Three pull requests have merged, and `packages/cli/src/bna/cli/common.py`
    holds what each one adds. Stop if anything is missing:
    - #1429, for `specs/0009-hide-stack-traces`: `configure_logging`,
      `log_level`, `run_app` and `Verbose`;
    - #1438: `console`;
    - #1410: `validate_region`, `resolve_fips_code` and their two Typer
      callbacks.
  - Compare these with `design.md`, which was written from the open pull
    requests. If one changed in a way that matters, update the specification
    first.
  - `git grep -n "Console(stderr=True)" packages` finds one line, in
    `common.py`, and `configure_logging` passes that `console` to `RichHandler`.
    If not, fix it first, with a test.
  - Outside the repository, save the `--help` of every command and subcommand of
    the four console scripts, with `COLUMNS=100`, and the list of tests from
    `uv run pytest --collect-only -q`. Tasks 5 and 10 compare them.
  - _Requirements: 4.1, 5.1, 5.2_

- [ ] 2. Move the city rules to the core library
  - [ ] 2.1 Move the code
    - Create `packages/lib/src/bna/lib/city_rules.py` with `validate_region` and
      `resolve_fips_code`, and remove both from
      `packages/cli/src/bna/cli/common.py`. Change only the parts of their
      docstrings that name the Typer callbacks.
    - In `common.py`, rename the two callbacks `validate_region_from_cli` and
      `resolve_fips_code_from_cli`, and make them call `city_rules`.
    - In `packages/batch/src/bna/batch/main.py`, call `city_rules` instead of
      `common`.
    - _Requirements: 2.3, 2.7, 4.6, 4.7_
  - [ ] 2.2 Test it
    - Move the tests of both functions from `packages/cli/tests/test_common.py`
      to `packages/lib/tests/test_city_rules.py`. The tests of the callbacks
      stay until task 3.4. Assertions do not change.
    - In `packages/batch/tests/test_main.py`, run `main.app()` with `sys.argv`
      patched, and test that a US city with an unknown state is one line on
      standard error with exit code 1, and that the FIPS code of a non-US city
      logs a warning and runs the analysis.
    - _Requirements: 4.2, 4.6, 4.7_
  - [ ] 2.3 Document it
    - Add `docs/source/lib/bna.lib.city_rules.rst`, and list it in
      `docs/source/lib/index.rst`.
    - _Requirements: 7.4_

- [ ] 3. Create the frontend library
  - [ ] 3.1 Move the files, in a commit that only moves
    - `packages/cli/src/bna/cli/common.py` to
      `packages/frontend/src/bna/frontend/options.py`, which keeps most of it.
    - `docs/source/cli/bna.cli.common.rst` to
      `docs/source/frontend/bna.frontend.options.rst`.
    - _Requirements: 2.1_
  - [ ] 3.2 Add the member
    - Create `packages/frontend/pyproject.toml` and
      `packages/frontend/src/bna/frontend/__init__.py`, as in `design.md`.
    - Add the member to the root `pyproject.toml` (six places) and to the
      `justfile`, as in `design.md`, then run `uv lock` and `just setup`.
    - In `Dockerfile`, add the wheel of `bna-frontend` to the `pip install`.
    - _Requirements: 2.1, 2.2, 2.5, 6.1, 6.3_
  - [ ] 3.3 Split the module
    - From `packages/frontend/src/bna/frontend/options.py`, move the `DEFAULT_*`
      values to `defaults.py`, `console` and `echo_cleaning_report` to
      `console.py`, `log_level` and `configure_logging` to `logs.py`, and
      `run_app` to `errors.py`, in the same folder.
    - Give each module a docstring that says what it holds, and replace the
      mentions of `common` in the docstrings and comments.
    - _Requirements: 2.1, 2.6, 5.2_
  - [ ] 3.4 Move the tests
    - Split what is left of `packages/cli/tests/test_common.py` between
      `test_options.py` (the callbacks), `test_logs.py` and `test_errors.py`, in
      `packages/frontend/tests/`, and remove it. Assertions do not change.
    - In `test_logs.py`, test that the handler that `configure_logging` adds
      uses `console.console`.
    - _Requirements: 2.5, 4.2, 4.6, 4.7, 5.1_
  - [ ] 3.5 Document it
    - Create `docs/source/frontend/index.rst` and one page each for `console`,
      `defaults`, `errors` and `logs`, named like the one of `options`. Update
      the title and the module of `bna.frontend.options.rst`.
    - List the new index in `docs/source/index.rst`, remove `bna.cli.common`
      from `docs/source/cli/index.rst`, and add `frontend` to the members in
      `docs/source/conf.py`.
    - _Requirements: 7.4_

- [ ] 4. Move the frontends to the new modules
  - [ ] 4.1 `bna-cli`
    - In each module of `packages/cli/src/bna/cli/` and each file of
      `packages/cli/tests/`, replace `common` by the new modules. Keep `lazy`
      imports lazy, and read the level as `logs.log_level`.
    - In `packages/cli/pyproject.toml`, add `bna-frontend` to the dependencies
      and to `[tool.uv.sources]`.
    - _Requirements: 1.2, 4.1, 5.1_
  - [ ] 4.2 `bna-bench` and `bna-cache-warmer`
    - Do the same in `packages/bench/src/bna/bench/main.py`,
      `packages/cache-warmer/src/bna/cache_warmer/main.py` and the tests of both
      members.
    - In both `pyproject.toml`, replace `bna-cli` by `bna-frontend`. Remove
      `rich` from the one of `bna-cache-warmer` if it is still there and nothing
      imports it.
    - _Requirements: 1.1, 1.2, 5.1, 6.2_
  - [ ] 4.3 `bna-batch`, in part
    - Do the same in `packages/batch/src/bna/batch/main.py` and its tests.
      `run_with` still comes from `bna.cli` until task 7.
    - In `packages/batch/pyproject.toml`, add `bna-frontend`.
    - _Requirements: 5.1_
  - [ ] 4.4 Update the changelog
    - In the `Unreleased` section of `CHANGELOG.md`, under **Changed**, say that
      `bna.cli.common` is removed and name the modules that replace it,
      `bna.lib.city_rules` included, with a link to #1450.
    - _Requirements: 7.5_

- [ ] 5. Checkpoint - first pull request
  - Run `uv lock`, then `just ci`.
  - Compare the `--help` of every command, and the list of tests, with the ones
    of task 1: the help is the same, and no test is lost.
  - `git grep -nwE "common" packages docs/source` finds no use of the old
    module, and no file named `common.py` is left.
  - `git log --follow packages/frontend/src/bna/frontend/options.py` reaches the
    commits from before the move.
  - _Requirements: 2.5, 2.6, 4.1, 4.2_

- [ ] 6. Move the code that runs a full analysis
  - [ ] 6.1 Move the files, in a commit that only moves
    - From `packages/cli/src/bna/cli/` to `packages/frontend/src/bna/frontend/`:
      `run_with.py` as `pipeline.py`, and `prepare.py`.
    - From `packages/cli/tests/` to `packages/frontend/tests/`:
      `test_run_with.py` as `test_pipeline.py`, and `test_prepare.py`.
    - _Requirements: 2.4_
  - [ ] 6.2 Write the library side
    - In `packages/frontend/src/bna/frontend/prepare.py`, keep `prepare_`,
      renamed `prepare_city`.
    - In `packages/frontend/src/bna/frontend/pipeline.py`, write `run_analysis`,
      `run_with_compose`, `remove_containers`, `configure_docker`,
      `export_local` and `save_results`, as in `design.md`. Change no message,
      default or order of the steps.
    - Give each function its full docstring. Those of `run_analysis` and
      `run_with_compose` say that the caller must have checked the city.
    - _Requirements: 2.4, 4.2, 4.3, 4.4, 4.5, 5.1_
  - [ ] 6.3 Write the `bna` side
    - Create again `packages/cli/src/bna/cli/prepare.py` with `app` and
      `prepare_cmd`, and `packages/cli/src/bna/cli/run_with.py` with `app` and
      `compose`. Their signatures, docstrings and decorators do not change.
    - Make `packages/cli/src/bna/cli/run.py`, `configure.py` (`docker`) and
      `export.py` (`local`, `local_custom`) call `bna.frontend.pipeline`, and
      remove `export._local`.
    - In `packages/cli/pyproject.toml`, remove `rich` if nothing imports it.
    - _Requirements: 2.4, 4.1, 4.2, 6.2_
  - [ ] 6.4 Split the tests
    - Create again `packages/cli/tests/test_prepare.py` and
      `packages/cli/tests/test_run_with.py` with the tests that stay, following
      the table of `design.md`, and remove them from `packages/frontend/tests/`.
    - In `packages/cli/tests/test_importer.py`, patch `bna.frontend.prepare` and
      `bna.frontend.pipeline` instead of `run_with`.
    - In `packages/frontend/tests/test_pipeline.py`, test which function of
      `exporter` `run_analysis` calls, and with which arguments, for each value
      of `exporter.Exporter`.
    - Assertions of the existing tests do not change.
    - _Requirements: 4.2, 4.3, 4.4, 4.5_
  - [ ] 6.5 Document it
    - Add `bna.frontend.pipeline.rst` and `bna.frontend.prepare.rst` to
      `docs/source/frontend/`, and list them in its `index.rst`.
    - _Requirements: 7.4_

- [ ] 7. Free `bna-batch`
  - In `packages/batch/src/bna/batch/main.py`, call `pipeline.run_with_compose`
    with the arguments given to `run_with.compose`.
  - In `packages/batch/pyproject.toml`, remove `bna-cli` from the dependencies
    and from `[tool.uv.sources]`, then run `uv lock`.
  - In `packages/batch/tests/test_main.py`, patch `main.pipeline` in the
    `compose` fixture.
  - _Requirements: 1.1, 1.2, 2.4, 4.3, 4.4, 4.5_

- [ ] 8. Add the guard
  - In `packages/lib/tests/test_workspace.py`, add `ALLOWED_MEMBERS`,
    `FRONTEND_ALLOWED_MEMBERS`, `forbidden_dependencies` and
    `forbidden_imports`, as in `design.md`, and one test of each over every
    member. Update the docstring of the file, which only speaks of shared
    settings.
  - Test both functions on fake members in `tmp_path`:
    - a dependency, an extra, a dependency group and a source;
    - `import bna.cli`, `from bna.cli import x`, `from bna import cli`, a `lazy`
      import, an import in a function and one under `if TYPE_CHECKING`;
    - `typer` in `bna-lib`, declared and imported;
    - an unknown member, which is checked as a frontend;
    - what is allowed, which is not reported.
  - Prove it on the real code: add `from bna.cli import root` to
    `packages/batch/src/bna/batch/main.py`, then `bna-cli` to its dependencies.
    Check that the suite fails each time and names the culprit, then revert.
  - _Requirements: 1.1, 1.2, 2.2, 2.3, 3.1, 3.2, 3.3, 3.4, 3.5_

- [ ] 9. Describe the new dependencies
  - `CLAUDE.md`: the changes listed in `design.md`.
  - `.github/CONTRIBUTING.md`: add `packages/frontend` and `packages/bench` to
    the workspace layout.
  - `CHANGELOG.md`: complete the entry of task 4.4 with the move of the code
    that runs a full analysis.
  - _Requirements: 7.1, 7.2, 7.3, 7.5_

- [ ] 10. Checkpoint - the whole workspace
  - Run `just ci`.
  - Compare the `--help` of every command, and the list of tests, with the ones
    of task 1, as in task 5.
  - `git grep -n "Console(stderr=True)" packages` finds one line, in
    `packages/frontend/src/bna/frontend/console.py`.
  - Build the wheels with `uv build --all-packages --wheel`, in a temporary
    folder. For each frontend, create an empty virtual environment, install its
    wheel with those of `bna-lib` and `bna-frontend`, and run its console script
    with `--help` and `--version`.
  - _Requirements: 1.3, 2.5, 4.1, 5.2, 6.2_

- [ ] 11. Checkpoint - the results
  - Needs the database, which a person starts with `just compose-up`. These
    commands erase the analysis it holds, and must run one at a time.
  - Run the `bna-bench` check of `CLAUDE.md`: every file is `SAME`.
  - Run the comparison of `bna-batch` with a fake `docker`, described in the
    Testing Strategy of `design.md`, for both cities: every file is `SAME`.
  - With the same fake `docker`, made to fail on `compose up` and then on
    `compose rm`, compare the output and the exit code of `bna-batch` and of
    `bna run-with compose` with the base, without a flag and with `-v`. Ignore
    the file name and line number that Rich prints at the end of a log line.
  - **By a person**, outside the sandbox: `just docker-build`, then run the
    image with `--version` and with `run-with compose --help`.
  - _Requirements: 4.2, 4.3, 4.4, 4.5, 6.1_

## Notes

- Task 9 edits `CLAUDE.md`, which an autonomous run may not do. In that case,
  leave that item to a person and say so in the pull request.
- Squash-merging folds the move-only commits into the edits, and git then loses
  the history of the files that changed most. Ask for "Rebase and merge" on both
  pull requests (`specs/learnings/workflow/large-rename-keeps-git-history.md`).
- Do not edit `uv.lock` by hand, nor the specifications 0008 and 0009.
- New function names take no leading underscore.
- `bna.cli.run` has a module variable `verbose` that nothing reads. Leave it.
- If #1448 is implemented first, its callers of `resolve_fips_code` move to
  `bna.lib.city_rules` with the others, in task 2.1.
