# Implementation Plan: bna-bench

## Overview

The member is built bottom-up, so that each step can be tested on its own:

1. the empty member, wired into the workspace and `just ci`, with `--version`;
2. the comparator, its rules and the report model, exposed as
   `bna-bench compare`: useful on its own, and needing neither git nor a
   database;
3. the building blocks of `run`: subprocesses, cities, work directory, trees,
   database, pipeline and timers, each with unit tests and mocked externals;
4. the `run` and `clean` commands that assemble them;
5. the acceptance runs against a real database, recorded in the pull request.

Paths are repo-relative. The package lives in `packages/bench/src/bna/bench/`
(no `packages/bench/src/bna/__init__.py`), and its tests in
`packages/bench/tests/`, one test module per source module. Every public
function gets full type hints and a pep257 docstring with **Parameters**,
**Returns** and **Raises** sections, and an xdoctest for the happy path where
practical. No function name starts with `_`. The quality command is `just ci`.

## Tasks

- [x] 1. Create the `bna-bench` workspace member
  - [x] 1.1 Add the member's packaging
    - Create `packages/bench/pyproject.toml`, modelled on
      `packages/batch/pyproject.toml`: `name = "bna-bench"`, dynamic version
      from `../../VERSION`, `requires-python = "~=3.15.0"`, dependencies
      `bna-cli`, `bna-lib` (workspace sources, unversioned),
      `typer>=0.29.2,<0.30`, `platformdirs>=4.14.0`;
      `[project.scripts] bna-bench = "bna.bench.main:app"`;
      `[tool.hatch.build.targets.wheel] packages = ["src/bna"]`; the same
      coverage and pytest sections.
    - Create `packages/bench/src/bna/bench/__init__.py` (module docstring only).
    - _Requirements: 11.1, 11.2_
  - [x] 1.2 Wire the member into the workspace
    - Root `pyproject.toml`: add `packages/bench` to
      `[tool.uv.workspace] members`, `bna-bench = { workspace = true }` to
      `[tool.uv.sources]`, `"bna-bench"` to `[dependency-groups] dev`,
      `packages/bench/src` and `packages/bench/tests` to `testpaths`,
      `packages/bench/src` to ruff `src` and ty `root`.
    - `justfile`: add `bench_pkg := pkg / "bench"` to `src_dirs` and
      `test_dirs`, and `--cov=bna.bench` to the `test` recipe.
    - Run `uv lock` (never edit `uv.lock` by hand).
    - _Requirements: 11.1, 11.2, 11.4_
  - [x] 1.3 Add the command line skeleton with `--version`
    - Create `packages/bench/src/bna/bench/main.py`: a
      `typer.Typer(no_args_is_help=True)` app whose callback carries `--version`
      with `callback=common.version_callback("bna-bench")` and `is_eager=True`,
      as in `packages/cache-warmer/src/bna/cache_warmer/main.py`; an `app()`
      entry point.
    - Create `packages/bench/tests/test_main.py`: `--version` prints the
      distribution's version and exits 0; `--help` on the subcommands does not
      read the distribution metadata (see
      `specs/learnings/runtime-errors/option-callback-runs-on-every-command.md`).
    - _Requirements: 11.3_
  - [x] 1.4 Document the member in `CLAUDE.md`
    - Add `packages/bench/` (`bna-bench`) to the Architecture list, next to
      `packages/batch/`, with its commands and the fact that it needs `git`,
      `uv` and a database started by a person, hyperfine being optional. Run
      `npx prettier --write --prose-wrap always CLAUDE.md`.
    - _Requirements: 11.1_

- [x] 2. Checkpoint: the empty member passes the quality checks
  - Run `just ci`: lint, docs, tests and `just check-wheels` pass, and the
    `bna-bench` wheel contains exactly `bna/bench/` and no `bna/__init__.py`.
  - Run `uv run bna-bench --version`.

- [x] 3. Write the normalisation rules
  - Create `packages/bench/src/bna/bench/rules.py`: `DEFAULT_TOLERANCE`,
    `IGNORED_COLUMNS` (`tdg_id`), `NOT_COMPARED_SUFFIXES` (Shapefile parts), the
    frozen dataclass `FileRule(key, set_columns)` and `FILE_RULES` with the keys
    and set-like columns of the design's table (13 destination layers keyed on
    `id`, with `blockid20` set-like).
  - Create `packages/bench/tests/test_rules.py`: every file in
    `bna.lib.core.exporter.TABLE_CATALOG` exported as CSV or GeoJSON has a rule,
    so a new export cannot be left out silently; no rule names an ignored column
    as its key.
  - _Requirements: 2.1, 2.3, 2.4, 2.5_

- [x] 4. Build the comparator
  - [x] 4.1 Load and normalise exported files
    - Create `packages/bench/src/bna/bench/compare.py` with `load_rows` (CSV
      through `csv.DictReader`; GeoJSON features as `properties` plus
      `__geometry__`; raises `ParseError` naming the file), `normalise` and
      `values_equal` (`math.isclose` with `rel_tol` and `abs_tol` equal to the
      tolerance), standard library only.
    - Tests in `packages/bench/tests/test_compare.py`: empty CSV strings,
      numeric strings, set-like lists sorted, other lists kept in order,
      geometries compared by value, tolerance edges (equal within, different
      beyond, any difference with tolerance 0), unparsable CSV and GeoJSON.
    - _Requirements: 1.6, 2.3, 2.5, 2.7_
  - [x] 4.2 Compare one file
    - Add `compare_file`: match rows by the rule's key, or as multisets when
      there is no rule or a key column is missing; columns as the union of both
      sides minus `IGNORED_COLUMNS`, reporting columns found on one side only;
      changed cells counted per column with one example (key, baseline value,
      candidate value).
    - Tests: reflexivity, symmetry, permuted rows, permuted set-like arrays, a
      changed `tdg_id` only (all Correctness Properties 1–5), rows only on one
      side, a column added, a file without a rule.
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.8, 3.1, 3.2, 3.3_
  - [x] 4.3 Compare two folders and the scores
    - Add `compare_folders` (every `.csv` and `.geojson` in either folder;
      `MISSING` naming the folder that has the file; `ERROR` for a file that
      cannot be parsed, the others still compared; Shapefile parts of both
      folders listed in `not_compared`) and `compare_scores`
      (`neighborhood_overall_scores.csv`, `score_id` → `score_normalized`, with
      the tolerance; `None` when a side has no scores file).
    - Tests: a fixture helper writing small export folders to `tmp_path`;
      `SAME`, `DIFFERS`, `MISSING` both ways, `ERROR`, Shapefile parts listed,
      scores unchanged and changed. No test uses git, a database or the network.
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.6, 3.4_

- [x] 5. Build the report model and its rendering
  - Create `packages/bench/src/bna/bench/report.py`: the frozen dataclasses of
    the design's Data Models (`Verdict`, `CellExample`, `FileComparison`,
    `ScoreChange`, `FolderComparison`, `CompareReport`, `Timing`, `OrderTiming`,
    `Setting`, `CityResult`, `RunReport`), `render_markdown`, `to_json` and
    `exit_code`.
  - Markdown: one table per folder or city, one example per changed column,
    scores, files not compared; the plain statement that the candidate changed
    no result when everything is `SAME`; for a run: refs and commits, cities,
    the per-city verdicts, a summary line (`SAME` / `DIFFERS` / failed counts),
    database settings with warnings, timings with the timer's name, and
    warnings.
  - Create `packages/bench/tests/test_report.py`: `exit_code` 0, 1, 2 for each
    case (Correctness Property 6); the "no result changed" statement present if
    and only if the exit code is 0; `to_json` round-trips through `json.loads`
    with the same content as the Markdown; no rendering contains "faster",
    "slower" or "significant" (Correctness Property 10).
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 4.1, 4.2, 4.3, 5.6, 7.7,
    8.3, 9.6, 9.7, 9.10, 10.5_

- [x] 6. Add the `compare` command
  - In `packages/bench/src/bna/bench/main.py`, add
    `compare BASELINE_DIR CANDIDATE_DIR [--tolerance FLOAT] [--json PATH]`:
    error naming a folder that is missing or not a directory (exit 2); Markdown
    on standard output; JSON written to `--json` when given; exit code from
    `report.exit_code`.
  - Tests in `packages/bench/tests/test_main.py` with `CliRunner`: missing
    folder, `--tolerance` changing the verdict, `--json` written, each exit
    code.
  - _Requirements: 1.1, 1.4, 1.5, 2.6, 3.6, 3.7, 4.1, 4.2, 4.3_

- [x] 7. Checkpoint: `bna-bench compare` works on real exports
  - Run `just ci`.
  - Run `uv run bna-bench compare` on two export folders of the same commit from
    `results/` (or from a `bna run` of Santa Rosa, NM): every file `SAME`,
    exit 0. Run it on a `main` export against a `--city-speed-limit 25` export:
    the spike's §5.5 changes (`ft_seg_stress`, `low_stress`, overall score) are
    reported, exit 1.

- [x] 8. Add the subprocess helper, cities and work directory
  - [x] 8.1 Subprocess helper
    - Create `packages/bench/src/bna/bench/process.py`: `run` (argument list, or
      a string run through the shell; working directory; environment; output
      appended to a log file whose first line is the command; returns the exit
      code) and `capture` (for git queries; raises on failure).
    - Create `packages/bench/tests/test_process.py`: exit codes, log content,
      environment passed, `capture` raising.
    - _Requirements: 8.5, 10.3_
  - [x] 8.2 Cities
    - Create `packages/bench/src/bna/bench/cities.py`: the frozen dataclass
      `City` with its `slug` (`bna.lib.core.analysis.osmnx_query`), and
      `read_cities` (required columns `country`, `region`, `city`, `fips_code`;
      other columns ignored; empty region falls back to the country; raises
      `CitiesError` naming the file and the missing column).
    - Create `packages/bench/tests/test_cities.py`: every
      `integration/e2e-cities-*.csv` file reads, including names with spaces,
      accents and apostrophes; a missing file; a missing column; a single city
      built from command line values.
    - _Requirements: 7.1, 7.2, 7.6_
  - [x] 8.3 Work directory and run folders
    - Create `packages/bench/src/bna/bench/workdir.py`: `default_work_dir`
      (`platformdirs.user_cache_path("bna-bench")`), `check_outside` (raises
      `WorkDirError` when the work directory is the repository root or below it,
      saying that the repository's linters and formatters would process the
      trees) and `new_run_dir` (`runs/<YYYYmmdd-HHMMSS>-<base7>-<cand7>/`).
    - Create `packages/bench/tests/test_workdir.py`: default path, refusal
      inside the repository (directly and through a symlink), acceptance
      outside, run folder name.
    - _Requirements: 6.5, 6.6, 8.5_

- [x] 9. Resolve refs and manage the trees
  - Create `packages/bench/src/bna/bench/trees.py`: `Commit`, `repo_root`,
    `resolve` (`git rev-parse --verify --quiet <ref>^{commit}`, no fetch),
    `check_ancestor` (`git merge-base --is-ancestor`; the error says to rebase
    on or merge the baseline), `ensure_tree` (reuse when `trees/<sha>.ready`
    exists; otherwise remove any leftover, `git worktree add --detach`,
    `uv sync --frozen --all-packages` in the tree without `VIRTUAL_ENV`, write
    the marker last; return the tree's `.venv/bin/bna`) and `clean`
    (`git worktree remove --force` for each tree under `<work-dir>/trees/`,
    `git worktree prune`, then remove the work directory).
  - Create `packages/bench/tests/test_trees.py` on a throwaway repository made
    with `git init` in `tmp_path`, with `uv sync` stubbed through `process.run`:
    a ref that does not resolve; ancestor and non-ancestor; creation, reuse with
    the marker, rebuild without it or after a failed sync; `clean`; and
    `git status --porcelain` and `HEAD` of the repository unchanged throughout
    (Correctness Property 7).
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 6.1, 6.2, 6.3, 6.4, 6.7_

- [x] 10. Connect to, configure and inspect the database
  - Create `packages/bench/src/bna/bench/database.py`: `check_reachable`
    (`SELECT 1` through `dbcore.create_psycopg_engine`; the error suggests
    `just compose-up`), `configure` (`dbcore.configure_db` with the cores, the
    memory and the user of the URL; no reload, no restart), `settings_snapshot`
    (the `pg_file_settings` join of the design; on failure returns `None` and a
    warning) and `setting_status` (unit conversion, `-1` as auto-tuned,
    `applied` / `not applied` / `waiting for a restart`). If it imports
    `sqlalchemy` directly, add `sqlalchemy>=2.1.6,<3` to
    `packages/bench/pyproject.toml` and run `uv lock`.
  - Create `packages/bench/tests/test_database.py`: `setting_status` on rows
    captured from PostgreSQL 18.1 before and after `pg_reload_conf()`
    (`work_mem` `32MB`/`4096 kB`, `shared_buffers` `1024MB`/`16384 × 8kB` with
    `pending_restart`, `wal_buffers` `-1`, unit-less values); an unset or
    unreachable database; a snapshot query that fails. The engine is mocked.
  - _Requirements: 10.1, 10.2, 10.4, 10.5, 10.6_

- [x] 11. Run the analysis in a tree
  - Create `packages/bench/src/bna/bench/pipeline.py`: `AnalysisOptions`
    (`lodes_year`, `worldpop_year`, `with_parts`), the command builders
    (`reset_command`, `import_command`, `compute_command`, `export_command`),
    `prepare` (`bna prepare --data-dir <work-dir>/inputs/<years> …`, once per
    city, with the baseline tree, reused by later runs since task 18) and
    `analyse` (`configure reset`, `import all`, `compute`, `export local-custom`
    in one tree, stopping at the first failure). Every call runs in the tree,
    with `DATABASE_URL` set, logging to the city's `prepare.log`, `baseline.log`
    or `candidate.log`.
  - Create `packages/bench/tests/test_pipeline.py` with `process.run` mocked:
    the command lines for a US city, a non-US city and a city with spaces and
    accents; the same options passed to both trees; `--with-parts` only on
    `compute`; `analyse` stopping at a failing stage and returning its exit
    code; both trees given the same inputs folder (Correctness Property 8).
  - _Requirements: 7.3, 7.4, 8.1, 10.1_

- [x] 12. Time the runs
  - Create `packages/bench/src/bna/bench/timing.py`: the `Timer` protocol,
    `HyperfineTimer`
    (`--warmup 1 --runs <n> --prepare <prep> --export-json <file>`, `-N` for a
    single-process command; parses
    `results[0].measurements[].time_wall_clock.value`), `PerfCounterTimer`
    (untimed preparation, one warm-up, `n` runs measured with
    `time.perf_counter`), `select_timer` (`shutil.which("hyperfine")`; one
    warning when absent), `summarise` (mean, sample standard deviation, runs)
    and `time_city` (orders A-B then B-A; compute stage by default, with
    `configure reset && import all` as the preparation; full pipeline
    `import all && compute && export local-custom <scratch>` with
    `configure reset` as the preparation; relative difference per order). Shell
    strings are built with `shlex.quote`.
  - Create `packages/bench/tests/test_timing.py`: `summarise`; parsing a trimmed
    hyperfine 2.0 JSON fixture in `packages/bench/tests/fixtures/`;
    `select_timer` with and without hyperfine (warning once); with `process.run`
    mocked, both timers make the same sequence of preparations, warm-ups and
    timed runs, in both orders (Correctness Property 11); the full-pipeline
    commands; a failing timed run.
  - _Requirements: 9.2, 9.3, 9.4, 9.5, 9.6, 9.8, 9.9, 9.10_

- [x] 13. Add the `run` and `clean` commands
  - [x] 13.1 `run`
    - Create `packages/bench/src/bna/bench/runner.py` (`Request`, `Plan`,
      `preflight`, `execute`, `run_city`) for the sequence below, and in
      `packages/bench/src/bna/bench/main.py`, add
      `run CANDIDATE [COUNTRY CITY [REGION] [FIPS_CODE]]` with `--baseline`
      (default `main`), `--cities`, `--runs` (default 1), `--full-pipeline`,
      `--tolerance`, `--lodes-year`, `--worldpop-year`, `--with-parts`,
      `--db-cores` (default 4), `--db-memory` (default 4096), `--work-dir` and
      `--database-url`, reusing the `bna.cli.common` option types.
    - Order: preflight (both refs resolve, ancestry, exactly one of a city or
      `--cities`, cities file valid, work directory outside the repository,
      database reachable, `uv` on `PATH`, timer selected when `--runs` ≥ 2),
      then the trees, then `database.configure` and `settings_snapshot`, then
      for each city: `prepare`, `analyse` for both trees, `compare_folders`, and
      `time_city` when `--runs` ≥ 2. A failing city is recorded with its log
      path and the run goes on. The run folder receives `report.md` and
      `report.json`; the Markdown also goes to standard output; the exit code
      comes from `report.exit_code`. The help text says to run one bench at a
      time per database.
    - Tests in `packages/bench/tests/test_main.py` with the building blocks
      mocked: each preflight error exits 2 before `ensure_tree` is called
      (Correctness Property 9); a city and `--cities` together, and neither,
      fail with the `integration/e2e-cities-*.csv` hint; `--runs 1` never calls
      a timer; a failing city still lets the next one run and exits 2; the
      report lists refs, commits, cities and settings.
    - _Requirements: 4.3, 5.1, 5.2, 5.6, 6.1, 6.5, 6.6, 7.2, 7.5, 7.7, 8.1, 8.2,
      8.3, 8.4, 8.5, 9.1, 9.9, 10.2, 10.4, 10.5, 10.6_
  - [x] 13.2 `clean`
    - Add `clean [--work-dir PATH]`, calling `trees.clean`; an error naming a
      worktree that cannot be removed exits 2, and a folder holding files that
      are not the bench's is refused untouched.
    - Tests: `clean` on a populated and on an empty work directory, on an
      unrelated folder, and on a locked worktree (`test_trees.py`).
    - _Requirements: 6.7_

- [x] 14. Checkpoint: the whole member passes the quality checks
  - Run `just ci`.
  - Run `uv run bna-bench run --help` and check that every option of task 13.1
    is listed.

- [x] 15. Acceptance runs (manual, recorded in the pull request)
  - Prerequisites, done by a person outside the sandbox: start the database with
    `just compose-up`; fetch #1318 and #1107 and rebase them on `main` locally
    (they are built on an older `main`, and the bench refuses a branch that does
    not contain its baseline).
  - [x] 15.1 Same commit twice on Santa Rosa, NM
    - Run the same commit as baseline and candidate (both use one tree):

      ```bash
      uv run bna-bench run main --baseline main \
        "united states" "santa rosa" "new mexico" 3570670
      ```

    - Every file is `SAME`, the exit code is 0, and the report states that the
      candidate changed no result.
    - _Requirements: 2.8, 4.1, 8.2_
  - [x] 15.2 The chain is faithful to `bna run`
    - Run `bna run` on Santa Rosa from the repository with
      `--data-dir <a copy of <work-dir>/inputs/default>`, so that it reads the
      bench's inputs, then
      `uv run bna-bench compare <bna-run-export> <bench-baseline-export>`:
      `SAME`. (Without it, `bna run` reads `./data`, whose extracts may be
      older: see `findings.md` 1.5.) Repeat on one non-US city of
      `integration/e2e-cities-XS.csv`, since `bna run` passes a city speed limit
      to the import for non-US cities and `bna import all` does not. Done on
      Orange, Australia: every file `SAME` but `residential_speed_limit.csv`
      (`city_speed` 30 against empty), a gap of `bna import all` recorded in
      `findings.md` 1.7 (#1332).
    - _Requirements: 8.1_
  - [x] 15.3 A refactor: #1318 on a cities file
    - `uv run bna-bench run <pr1318-rebased> --cities <xs-us.csv>` (a CSV of the
      US cities of `integration/e2e-cities-XS.csv`, kept in a scratch folder,
      not committed): every city `SAME`, exit 0.
    - Done on all six cities of `integration/e2e-cities-XS.csv`, the two non-US
      ones included: 6 of 6 `SAME`, exit 0, in 5 min 47 s.
    - _Requirements: 5.1, 7.1, 8.3_
  - [x] 15.4 A methodology change: #1107 on Northfield, MN
    - Run:

      ```bash
      uv run bna-bench run <pr1107-rebased> \
        "united states" northfield minnesota 2746924
      ```

    - The result is `DIFFERS`, localised to the columns the change reaches; the
      exit code is 1.
    - First planned on St. Louis Park, MN, whose OSM data holds none of the tags
      #1107 reads: every file `SAME`, exit 0, which is right (`findings.md`
      3.4). Northfield holds 13 such ways: `DIFFERS`, exit 1, in
      `neighborhood_ways.geojson` (`ft_bike_infra` 43 rows, `tf_bike_infra` 37,
      and `functional_class` 80, promoted to tertiary by
      `class_adjustments.sql`) and `mileage.csv` (lane mileage 11.21 → 12.90);
      stress, block pairs and scores unchanged.
    - _Requirements: 3.2, 3.3, 3.4, 4.2_
  - [x] 15.5 Timing with and without hyperfine
    - Run the following, then the same again with hyperfine hidden from `PATH`:

      ```bash
      uv run bna-bench run main --runs 3 \
        "united states" "santa rosa" "new mexico" 3570670
      ```

    - Both reports give mean ± σ per ref and order with no verdict; the second
      shows the warning and names the built-in timer; the database settings
      section warns about the settings not in effect (#1331).
    - _Requirements: 9.1, 9.2, 9.3, 9.6, 9.7, 9.8, 9.9, 9.10, 10.5, 10.6_
  - [x] 15.6 Clean up
    - `uv run bna-bench clean`: the trees and the work directory are gone,
      `git worktree list` shows only the repository, and `git status` is
      unchanged.
    - _Requirements: 6.2, 6.7_

- [x] 16. Render the report on a terminal
  - Create `packages/bench/src/bna/bench/display.py` (`Format`, `resolve`,
    `print_report`): `auto` renders the Markdown with Rich when standard output
    is a terminal and writes it as is otherwise; `--format rich` and
    `--format markdown` force either. Declare `rich>=15.0.0,<16` in
    `packages/bench/pyproject.toml` and run `uv lock`.
  - In `packages/bench/src/bna/bench/main.py`, add `--format` to `compare` and
    `run`, and print both reports with `display.print_report`; `report.md` stays
    Markdown.
  - Tests in `packages/bench/tests/test_display.py` (each format on and off a
    terminal, `NO_COLOR`) and `packages/bench/tests/test_main.py` (`--format` on
    both commands, an unknown format, `report.md` under `--format rich`).
  - _Requirements: 3.6, 3.8_

- [x] 17. Lay the report out for reading
  - In `packages/bench/src/bna/bench/report.py`, render both reports in the
    layout the team chose (design, `report.py`): headline, overview of the
    cities, the cities that are not `SAME` first with their scores and one table
    per changed file, the `SAME` files on one line, then timing, run details
    and, last, the database settings with every setting and its status.
  - Tests in `packages/bench/tests/test_report.py` (headline, overview, section
    order, settings last, whole example keys, shortest distinct values) and
    updated assertions in `packages/bench/tests/test_main.py`.
  - _Requirements: 1.2, 3.1, 3.2, 3.3, 3.4, 3.5, 7.7, 8.3, 9.6, 9.10, 10.5,
    10.6_

- [x] 18. Fix the spec review's findings, and reuse cached data
  - In `packages/bench/src/bna/bench/runner.py` and
    `packages/bench/src/bna/bench/main.py`, make the work directory absolute.
  - In `packages/bench/src/bna/bench/compare.py`, give a `MISSING` file the rows
    of the side that has it (`ERROR` when it cannot be read), and report a
    feature whose properties are not an object as `ERROR`.
  - In `packages/bench/src/bna/bench/cities.py`, normalise the country as
    `bna prepare` does (`usa`, `us`).
  - In `packages/bench/src/bna/bench/trees.py`, turn a folder that cannot be
    deleted into a `TreeError`.
  - In `packages/bench/src/bna/bench/report.py`, count the cities in every
    headline, use `rules.NOT_COMPARED_SUFFIXES`, and name the inputs folder.
  - In `packages/bench/src/bna/bench/pipeline.py`, drop `--cache-dir` so that
    `bna prepare` uses `bna`'s own download cache, and prepare into
    `<work-dir>/inputs/<years>` (`shared_data_dir`), reused by later runs;
    `packages/bench/src/bna/bench/timing.py` reads the same folder, and
    `trees.WORK_DIR_ENTRIES` lists `inputs` instead of `cache`.
  - Tests for each fix in `packages/bench/tests/`.
  - _Requirements: 3.1, 6.5, 7.2, 7.3, 1.6, 6.7, 8.3, 10.3, 10.7_

- [x] 19. Close the review's open points
  - In `packages/bench/src/bna/bench/compare.py`, record in
    `FileComparison.unkeyed` why a file's rows were compared as multisets, and
    in `packages/bench/src/bna/bench/report.py`, say so in its section.
  - In `packages/bench/src/bna/bench/runner.py`, record a city whose trees
    exported no CSV or GeoJSON file as failed; in
    `packages/bench/src/bna/bench/main.py`, stop `compare` with exit code 2 when
    neither folder holds one.
  - Tests in `packages/bench/tests/test_compare.py`, `test_report.py` and
    `test_main.py`.
  - _Requirements: 1.7, 3.2, 8.6_

- [x] 20. Final checkpoint
  - Run `just ci` before committing.
  - Paste the acceptance reports (15.1–15.5) into the pull request description.

## Notes

- **No `bna run` in the bench.** The chain `configure reset` → `import all` →
  `compute` → `export local-custom` after a single `prepare` keeps both trees on
  the same inputs; task 15.2 checks that it exports what `bna run` would.
- **Settings warnings are expected** on every run until #1331 is fixed: the
  bench reports the settings in effect, it does not reload the server.
- **Exports made before #1330** still compare cleanly: `tdg_id` stays ignored
  and the arrays stay set-like. Destination layers and `path_id` are numbered in
  cluster order, so a change in clustering shows up as renumbered ids.
- **Tests never need the database, the network or hyperfine**: externals go
  through `process.run` and the engine helpers, which the tests mock. Git tests
  use a throwaway repository in `tmp_path`.
- **Serial runs only**: two runs against the same database would reset each
  other's tables; there is no lock, only the help text of task 13.1.
- Not in this plan (out of scope in `requirements.md`): a renderer of the JSON
  report, geometry tolerance and v5 mappings, timing thresholds, running in CI,
  concurrent runs, and a page on the documentation website (a later pull
  request; only `CLAUDE.md` is updated here, task 1.4).
