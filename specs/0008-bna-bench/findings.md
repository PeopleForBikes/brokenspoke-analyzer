# Findings: bna-bench

Everything non-obvious learned while implementing this feature: behavior that
looks like a bug unless you know it is deliberate, traps in the libraries and
tools, and what worked. Each entry says what the rule is, how it was caught, and
what it cost.

Status: complete for every task (1–20), acceptance runs included. Keep it
current as the code changes.

## 1. Behavior that does not survive a naive implementation

### 1.1 Only plain decimal strings become numbers

CSV values are strings, and the comparator turns numeric ones into floats so the
tolerance applies (`packages/bench/src/bna/bench/compare.py:45`, `NUMBER`).
`float()` alone would be wrong: it also accepts `"nan"`, `"inf"`, `"infinity"`
and `"1_000"`, and `float("nan") != float("nan")`, so a NaN in both exports
would be reported as a changed cell on every run. Only strings matching a plain
decimal or scientific pattern are converted; the rest stay strings and compare
exactly.

**Caught by**: writing the doctests of `normalise` (`"nan"` stays `"nan"`).

**Cost**: none in practice yet (no export holds NaN today), but a false
`DIFFERS` on every run once one does.

### 1.2 A boolean only equals a boolean

In Python `True == 1` and `True == 1.0`, so a column switching from `true` to
`1` would compare equal. The comparator treats a type change between a boolean
and a number as a change (`compare.py:218`, `values_equal`): it is a change of
the output format, which matters for the v4 → v5 comparisons the spec keeps
open.

**Caught by**: `test_values_equal[True-1.0-1e-09-False]` failed on the first
implementation, which only special-cased numbers.

**Cost**: a silent `SAME` on a real format change.

### 1.3 A key that is not unique falls back to a multiset comparison

Rows are matched by their natural key (`rules.py`), but nothing in the exports
guarantees that a key is unique. Indexing by key would silently keep the last
row of each duplicate and hide the others. `index_by_key` (`compare.py:272`)
returns `None` when a key repeats, and `compare_file` then compares the rows as
multisets, which still finds every difference but without per-column examples.
The same happens for a file with no rule and for one whose key column is missing
on one side. The spec review noted that Requirements 3.2 and 3.3 asked for a
per-column breakdown of every `DIFFERS` file; the team amended them
(2026-12-06): `FileComparison.unkeyed` records why the rows had no key, and the
report says "Compared as a multiset (reason): rows are matched whole, so the
changes are not broken down by column."

**Caught by**: `test_duplicate_keys_fall_back_to_multiset`.

**Cost**: without it, any change in a duplicated row is invisible.

### 1.4 `bna prepare` uses `bna`'s own download cache

`bna prepare` caches its downloads in `bna`'s user cache folder
(`bna.lib.file_utils.get_user_cache_dir`,
`~/Library/Caches/brokenspoke-analyzer` on macOS). The first version passed
`--cache-dir <work-dir>/cache` to keep every write inside the work directory, as
Requirement 10.3 then demanded; but that cache duplicated the one `bna` already
keeps (322 MB for Santa Rosa), and `bna-bench clean` emptied it, so the next run
downloaded everything again. The team chose to reuse cached data wherever
possible instead (2026-12-06): Requirement 10.3 now allows the caches of `bna`
and `uv`, and the new 10.7 asks for their reuse. `pipeline.prepare_command`
(`packages/bench/src/bna/bench/pipeline.py`) no longer passes `--cache-dir`, and
`clean` leaves `bna`'s and `uv`'s caches alone.

**Caught by**: reading `bna prepare --help` while writing the pipeline; then the
spec review, which noticed that `uv sync` already wrote to `uv`'s cache.

**Cost**: one full re-download after every `clean` in the first version.

### 1.5 Bench exports only compare with exports made on the same inputs

The bench prepares its inputs from its own cache (entry 1.4), so its first run
downloads the latest extracts, whereas `bna run` in the repository reuses
whatever `./data` already holds. During acceptance 15.2, `bna run` read the New
Mexico extract of 1 December (133 MB) and the bench the one of 5 December (137
MB): `bna-bench compare` reported 12 files `DIFFERS`
(`neighborhood_ways.geojson` 648 → 668 rows) with no code difference at all.
Given a copy of the bench's `data/` folder (`bna run --data-dir …`, since
`bna prepare` keeps files already there), `bna run` exported exactly what the
bench's chain did: every file `SAME`.

Within a bench run this cannot happen: both trees read the one `data/` folder
prepared once (Correctness Property 8). It matters when comparing a bench export
with one made elsewhere with `bna-bench compare`.

**Caught by**: acceptance task 15.2.

**Cost**: one false alarm; a reviewer comparing exports of different dates would
see the same.

### 1.6 A city's prepared inputs are kept once, not once per run

`bna prepare` writes the city's prepared inputs into its data folder: 514 MB for
Santa Rosa (XS), mostly copies of cached downloads (the state's OSM extract, the
census blocks, the LODES file). The first version prepared into each run's
folder, so three runs of one city held 1.5 GB of identical inputs. The data
folder is now `<work-dir>/inputs/<years>` (`pipeline.shared_data_dir`), shared
by every run with the same `--lodes-year` and `--worldpop-year`; a run folder
keeps only its exports and logs (about 5 MB per city). `bna prepare` copies a
file only when the data folder lacks it
(`bna.lib.datastore.BNADataStore.copy_to_store`), so a later run copies nothing
and a prepare that failed half-way is completed by the next one.

The inputs are therefore as old as the first run that prepared them, as with
`bna`'s own `./data`: `bna-bench clean` (or another `--work-dir`) prepares fresh
ones. The first run of a city after a clean took 7 min 48 s, of which about 7
min downloading; the tree took 2 s (uv reuses its own cache) and each analysis
about 22 s.

**Caught by**: acceptance task 15.1, from the file timestamps and sizes of the
run folders; the team asked for cached data to be reused.

**Cost**: 514 MB per run and city, until the change.

### 1.7 For non-US cities, `bna import all` leaves the city speed limit empty

For a non-US city, `bna run` sets the city speed limit to
`DEFAULT_CITY_SPEED_LIMIT` (30) and passes it to the import
(`packages/cli/src/bna/cli/run_with.py`, `city_speed_limit_override`).
`bna import all`, which the bench runs, has no such option
(`packages/cli/src/bna/cli/importer.py`), so the import looks the city up in the
US city speed limits and finds nothing. Repeating acceptance 15.2 on Orange,
Australia, with `bna run` given a copy of the bench's inputs: 21 of 22 files and
every score `SAME`; `residential_speed_limit.csv` differs in one cell,
`city_speed` 30 for `bna run` and empty for the bench. The ways' stress is
unaffected, because `bna prepare` already wrote the speed limit into the non-US
inputs (`analysis.change_speed_limit`).

Within a bench run both trees run the same chain, so the comparison is sound;
the cell only differs from `bna run`'s exports. The bench cannot pass a new
option to the import, since it runs each tree's own `bna` and older trees lack
it. The fix belongs to `bna import all`, giving non-US cities the default as
`bna run` does, in its own pull request (#1332); a bench run across that fix
will then show this one cell as `DIFFERS`, as it should.

**Caught by**: the spec review (reading `run_with.py` against `importer.py`),
confirmed by acceptance 15.2 on Orange, Australia.

**Cost**: none in the bench; one cell of `bna run` parity for non-US cities.

### 1.8 Nothing to compare is a failure, not "no change"

A `bna export local-custom` that exits 0 but writes no file would leave two
empty export folders, and an empty comparison reads as `SAME`: the run would
have exited 0 with "The candidate changed no result". `runner.run_city` now
records such a city as failed, naming both logs, and `bna-bench compare` stops
with exit code 2 when neither folder holds a CSV or GeoJSON file (Requirements
1.7 and 8.6).

**Caught by**: the spec review.

**Cost**: none; a silent false `SAME` before the fix.

## 2. Library and tooling traps

### 2.1 Ruff wants annotation-only imports `lazy`, after the eager ones

The repository targets Python 3.15, so ruff's `TC003` asks for
`lazy from collections.abc import Mapping` (PEP 810) instead of a
`TYPE_CHECKING` block when an import only serves annotations, and its isort
rules (`I001`) place `lazy` imports after the eager ones of the same section.
`isort --check` (the repository's other import checker) accepts that order, so
the two do not fight. `ruff check --fix` sorts them but does not apply the
`lazy` change itself (an unsafe fix): it has to be written by hand.

**Caught by**: `just lint-python` on `rules.py` and `report.py`.

### 2.2 `pending_restart` stays false until the server reloads

`bna configure` writes `postgresql.auto.conf` with `ALTER SYSTEM` and never
reloads (#1331). On PostgreSQL 18.1, right after it, `shared_buffers` reads
`1024MB` written and `16384 × 8kB` (128 MB) in effect, but
`pg_settings.pending_restart` is **false**: PostgreSQL only sets it when a
reload meets a `postmaster` setting it cannot apply. Keyed on `pending_restart`
alone, the report would say "not applied" (as if a reload would do) for settings
that need a restart. `setting_status` takes `restart_needed`, which
`settings_snapshot` sets from `context = 'postmaster' OR pending_restart`
(`packages/bench/src/bna/bench/database.py`, `settings_snapshot`).

Likewise, `pg_file_settings.applied` does not mean "in effect": it is true for
`work_mem` while 4 MB of the 32 MB written are in effect. It means the value
_could_ be applied by a reload, and is false only for the `postmaster` ones.

**Caught by**: capturing the rows of the settings query on the database left
configured but not reloaded, before writing `setting_status`.

**Cost**: a misleading warning on every run until #1331 is fixed.

### 2.3 hyperfine 2.0 wants `-S` or `-N` for shell syntax

hyperfine 2.0.0 refuses a benchmark command holding unquoted shell syntax:

```text
Error: Command 'sleep 0.01 && true' contains unquoted shell syntax ('&&').
Explicitly choose how to execute it:
  -S / --shell=default  Interpret shell syntax.
  -N / --shell=none     Run directly, passing '&&' as a literal argument.
```

`-S` is a plain flag: `-S default` makes `default` the command (exit 127). The
`--prepare` command runs through the shell in both modes, so a `reset && import`
chain works even with `-N`. `HyperfineTimer.arguments`
(`packages/bench/src/bna/bench/timing.py`) passes `-N` with a quoted
`shlex.join` for the compute stage (one process), and `-S` for the full-pipeline
chain. Arguments with spaces and accents (`'cañon city'`) survive `-N`'s
splitting.

**Caught by**: probing hyperfine 2.0.0 by hand before writing the timer, with
both modes, a failing command and quoted arguments.

**Cost**: without `-S`, every `--full-pipeline` timing would fail at once.

### 2.4 Rich cuts wide table cells; the test runner is never a terminal

`display.print_report` (`packages/bench/src/bna/bench/display.py`) renders the
report with Rich on a terminal. Rich fits a table to the terminal's width by
wrapping cells, and cuts the ones it cannot wrap with `…`. On the first layout,
the file table of a `DIFFERS` city lost the end of
`neighborhood_census_blocks.geojson` even at 120 columns, because the "Changed
cells" column took the rest; `mdcat` 2.20 wraps the name instead. This weighed
in the choice of the current layout (3.3), whose widest table, a changed file's
columns, fits in 100 columns on Santa Rosa with nothing cut. At 80 columns Rich
still cuts long column names and the composite keys of
`neighborhood_connected_census_blocks.csv`; `--format markdown | mdcat` shows
them whole.

`CliRunner` gives the command a stream that is not a terminal, so every
command-line test reads Markdown under `auto`; the rendering is tested by
forcing `--format rich`, and `auto` on a terminal with a `StringIO` whose
`isatty()` returns true. A real terminal was checked with
`script -q /dev/null uv run bna-bench compare …`.

**Caught by**: rendering the Santa Rosa `DIFFERS` report on a pseudo-terminal
after adding `--format`.

**Cost**: none in code; it constrained the report layout (3.3).

### 2.5 The root `.gitignore` ignores every `data/` folder

The hyperfine fixture first lived in `packages/bench/tests/data/`, and every
test passed locally, but `git status` never listed it: line 32 of the root
`.gitignore` (`data/`, meant for the analysis inputs) matches any folder named
`data` anywhere in the repository. Committed as is, `test_timing.py` would have
failed in CI with a missing file. The fixture now lives in
`packages/bench/tests/fixtures/`; test fixtures of any member should not go in a
folder named `data`.

**Caught by**: reviewing the untracked files before the first commit.

**Cost**: none, caught before committing.

### 2.6 A relative executable is looked up from the subprocess's `cwd`

`subprocess` looks up a relative program path from the `cwd` it is given, not
from the caller's working directory. With `--work-dir relative`, each tree's
`bna` (`relative/trees/<sha>/.venv/bin/bna`) was started with the tree as `cwd`,
so it was not found and every city failed with exit code 127; the data and
export paths would have pointed inside the tree as well. `runner.preflight`
(`packages/bench/src/bna/bench/runner.py`) now makes the work directory
absolute, and `--work-dir` has `resolve_path=True`.

**Caught by**: the spec review, which reproduced the `OSError` in a scratch
folder.

**Cost**: none in a real run (the default work directory is absolute); any
relative `--work-dir` would have failed every city.

### 2.7 Typer colours its output on GitHub Actions, even when it is not a terminal

Typer 0.29 forces Rich's terminal mode, colours included, as soon as
`GITHUB_ACTIONS`, `FORCE_COLOR` or `PY_COLORS` is set, whether the output is a
terminal or not (`typer/rich_utils.py`, `FORCE_TERMINAL`, read once at import).
`test_unexpected_exception_exits_2` (`packages/bench/tests/test_main.py`)
checked that the traceback ends with `RuntimeError: boom`: it passed locally and
under `just ci`, but failed on GitHub Actions, where the ANSI codes split the
text between `RuntimeError:` and `boom`. The test now matches against
`click.unstyle` of the output. `_TYPER_FORCE_DISABLE_TERMINAL` turns the
behaviour off, but Typer reads it at import too, so a test cannot set it once
Typer is loaded.

Any test that reads Typer's styled output (tracebacks, Rich help) should strip
the codes first. Every other test of the workspace passes with `GITHUB_ACTIONS`
set (419 in all, after the fix).

**Caught by**: CI on #1329; reproduced locally with
`env -i HOME=<empty> PATH=… CI=true GITHUB_ACTIONS=true uv run pytest packages/bench`.

**Cost**: one red CI run after the push.

## 3. Method — what actually worked

### 3.1 Check the comparator on exports whose differences are known

Two sets of real exports make a ready-made test set, with the expected answer
known in advance:

- The exports of the #1328 work: two `main` runs of Santa Rosa and of Rehoboth
  Beach, and one run of the #1330 branch. The two `main` runs differ under
  `diff -r` (random `tdg_id`, unordered arrays, float noise) and must be `SAME`;
  `main` against #1330 must show exactly the 12 renumbered `path_id` cells and
  nothing else.
- `main` on Santa Rosa against `main --city-speed-limit 25`, the spike's §5.5
  change: it must report the same counts as the prototype.

All held. `bna-bench compare` gives exactly the spike's figures (`ft_seg_stress`
375, `tf_seg_stress` 374, `low_stress` 2,496, `low_stress_cost` 2,550, overall
score 18.51 → 36.81), and, thanks to the destination keys in `rules.py`, the
changed `pop_low_stress` and `pop_score` of each destination layer where the
prototype only saw "8 rows only on each side". A city pair takes about 0.25 s,
against 2.4 s for the prototype.

**Caveat**: `bna run` on a database that still holds a previous analysis fails
with `DuplicateTable` (`neighborhood_cycwys_ways_vertices_pgr`); reset it first
(`bna configure reset`), as the bench's pipeline does before each tree.

### 3.2 Identical code is the noise floor of a timing

Acceptance 15.5 timed `main` against itself on Santa Rosa (compute stage, 3 runs
after 1 warm-up, both orders), once per timer:

| Timer                        | A-B baseline  | A-B candidate | A-B     | B-A baseline  | B-A candidate | B-A    |
| ---------------------------- | ------------- | ------------- | ------- | ------------- | ------------- | ------ |
| hyperfine                    | 5.38 ± 0.67 s | 5.32 ± 0.57 s | −1.2 %  | 5.02 ± 0.01 s | 4.98 ± 0.01 s | −0.8 % |
| built-in                     | 5.05 ± 0.06 s | 5.68 ± 1.11 s | +12.5 % | 5.03 ± 0.03 s | 5.03 ± 0.01 s | −0.0 % |
| hyperfine (re-run, same day) | 5.08 ± 0.09 s | 5.00 ± 0.03 s | −1.6 %  | 5.82 ± 1.12 s | 5.35 ± 0.19 s | −8.1 % |
| built-in (re-run, same day)  | 5.09 ± 0.11 s | 5.01 ± 0.03 s | −1.5 %  | 4.99 ± 0.03 s | 4.98 ± 0.02 s | −0.2 % |

One slow run moved the built-in A-B figure by 12.5 % with no code difference,
and on the re-run (after the report layout changed) one slow baseline run moved
hyperfine's B-A figure by −8.1 %; the other order and the deviation both show it
is noise. This is why the report gives both orders and σ, and never labels a
difference (Requirement 9.7). Three runs of a 5 s stage are too few to read a
change below about 10 %.

**Caught by**: acceptance task 15.5.

**Cost**: none; it calibrates how to read the timing section.

### 3.3 Choose the report layout from prototypes on real exports

The first report put the 16 database settings before any result, listed every
`SAME` file, and packed all changed columns of a file into one table cell. Three
layouts were rendered from the same real data (Santa Rosa against
`--city-speed-limit 25`, two runs of Rehoboth Beach, an invented failure) and
read in a terminal with `mdcat` and Rich; the team chose the overview-first
layout and asked for the database settings last, as a full table with a status
column (`packages/bench/src/bna/bench/report.py:render_run`). Two rules came out
of reading real values:

- Floats are shown with 4 significant digits, or more until both sides differ
  (`show_pair`): `0.15764091537398248 → 0.9655352480417755` becomes
  `0.1576 → 0.9655`, and a change in the 8th digit still shows. The JSON keeps
  every digit.
- The example key is never shortened: the 60-character cap cut the composite key
  of `neighborhood_connected_census_blocks.csv` in the middle of its second
  block id, which made the row impossible to find.

**Caught by**: the team's review of the first report, and the prototypes.

**Cost**: one rewrite of the renderer, and a throwaway prototype script.

### 3.4 Pick the acceptance city from the tags the change reads

The spike proposed St. Louis Park, MN, to exercise #1107, which changes how
`bike_infra.sql` reads `cycleway:left:oneway`, `cycleway:right:oneway` and
`opposite_track`. The bench reported every file `SAME` (exit 0), and it was
right: the city's OSM data holds none of those tags. Its candidate tree had run
its own `bna`, whose `bike_infra.sql` differed from the baseline's, so a `SAME`
there says "nothing to change here", not "the bench missed it".

Filtering the state extract the bench had already cached found the cities that
do hold them, in a minute:

```bash
osmium tags-filter -o tagged.osm.pbf <work-dir>/inputs/default/<slug>/minnesota-latest.osm.pbf \
  'w/cycleway:left:oneway' 'w/cycleway:right:oneway' \
  'w/cycleway:left=opposite_track' 'w/cycleway:right=opposite_track'
osmium export -f geojsonseq -o tagged.geojsonseq tagged.osm.pbf
```

54 ways in Minnesota, mostly in Minneapolis and St. Paul (large), and 13 in
Northfield (small), whose FIPS code is in the cached Census place file
(`tl_2025_27_place.zip`, `2746924`). On Northfield the bench reported `DIFFERS`
(exit 1): `ft_bike_infra` (43 rows) and `tf_bike_infra` (37) of
`neighborhood_ways.geojson`, `functional_class` (80 rows, residential →
tertiary, a knock-on effect of `class_adjustments.sql`, which runs right after
`bike_infra.sql`) and the lane mileage (11.21 → 12.90); stress, block pairs and
scores unchanged.

**Caught by**: acceptance task 15.4.

**Cost**: one run on the wrong city; a reviewer reading that `SAME` as "#1107
changes nothing" would have been misled.
