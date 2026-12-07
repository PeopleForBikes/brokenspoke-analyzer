# Design Document: bna-bench

## Overview

`bna-bench` is a new workspace member, `packages/bench`, that installs the
`bna-bench` console script with three commands: `compare`, `run` and `clean`.
Its core is a comparator written with the standard library only (`csv`, `json`,
`math`), which reads two export folders and reports, file by file, what changed.
Its normalisation rules (natural keys, ignored columns, set-like columns,
tolerance) are typed constants in one module. `compare` exposes the comparator
alone. It needs no git, no database and no network, so it also serves for v5
parity later.

`run` drives everything else as subprocesses. It resolves the baseline and
candidate refs, checks that the candidate contains the baseline, and builds each
commit in its own detached `git worktree` with its own virtual environment, in a
work directory outside the repository. For each city, it prepares the inputs
once with the baseline tree (into a folder of the work directory that later runs
reuse, with downloads from `bna`'s own cache), runs `bna import all`,
`bna compute` and `bna export local-custom` in each tree, and compares the two
exports. When `--runs` is 2 or more, it then times each tree in both orders,
with hyperfine when it is installed and with `time.perf_counter` otherwise,
under the same protocol. The report records the refs, cities, verdicts, timings
and the database settings in effect, on standard output (rendered with Rich on a
terminal, Markdown otherwise) and as Markdown and JSON files.

The bench never imports the code of the trees it builds: it calls each tree's
own `bna` executable. It imports `bna-lib` and `bna-cli` (the versions in its
own environment) only for the shared Typer option types, the version callback,
the city slug (`analysis.osmnx_query`), the database engine and `configure_db`.

## Architecture

```text
bna-bench compare A B                 bna-bench run <candidate> [city] [--cities csv]
        │                                     │
        ▼                                     ▼
  compare.compare_folders ◄──────┐      preflight (refs, ancestry, cities, work dir,
        │                        │                 database, uv, hyperfine)
        ▼                        │            │
  report (model)                 │            ▼
   ├─ render_markdown → display │      trees.ensure_tree(baseline), ensure_tree(candidate)
   └─ to_json → file             │        git worktree add --detach + uv sync --frozen
                                 │            │
                                 │            ▼
                                 │      database.configure + settings_snapshot
                                 │            │
                                 │            ▼  for each city
                                 │      pipeline.prepare (baseline tree, once)
                                 │      pipeline.analyse (baseline), analyse (candidate)
                                 └───── compare.compare_folders(baseline export, candidate export)
                                              │
                                              ▼  if --runs ≥ 2
                                        timing: order A-B, then B-A
                                          HyperfineTimer | PerfCounterTimer
                                              │
                                              ▼
                                        report.md + report.json in the run folder
```

Every external tool (`git`, `uv`, `hyperfine`, each tree's `bna`) is called
through one helper, `process.run`, which logs the command line to the city's log
file and returns the exit code. Nothing goes through a shell except hyperfine's
`--prepare` and the full-pipeline command, which chain stages with `&&`; their
arguments are quoted with `shlex.quote`.

## Components and Interfaces

All paths are under `packages/bench/src/bna/bench/`. There is no
`src/bna/__init__.py` (PEP 420 namespace, `CLAUDE.md`).

### `main.py`: the command line

A `typer.Typer(no_args_is_help=True)` app, with a callback that carries
`--version` through `common.version_callback("bna-bench")`, like
`packages/cache-warmer/src/bna/cache_warmer/main.py`. It parses options and
delegates; it holds no logic. `app()` is the console script entry point.

```text
bna-bench compare BASELINE_DIR CANDIDATE_DIR [--tolerance FLOAT] [--json PATH]
    [--format auto|rich|markdown]   default: auto

bna-bench run CANDIDATE [COUNTRY CITY [REGION] [FIPS_CODE]]
    [--baseline REF]            default: main
    [--cities CSV]              exclusive with COUNTRY CITY …
    [--runs INT]                default: 1 (results only)
    [--full-pipeline]           time import + compute + export instead of compute
    [--tolerance FLOAT]         default: 1e-9
    [--lodes-year INT] [--worldpop-year INT] [--with-parts PART …]
    [--db-cores INT]            default: 4
    [--db-memory INT]           default: 4096 (MB)
    [--work-dir PATH]           default: platformdirs user cache dir "bna-bench"
    [--database-url URL]        env var: DATABASE_URL
    [--format auto|rich|markdown]   default: auto

bna-bench clean [--work-dir PATH] [--dry-run] [--quiet]
```

`--lodes-year` and `--with-parts` reuse the `Annotated` types of
`bna.cli.common` (`LODESYear`, `ComputeParts`). Three options are the bench's
own: `--database-url` is optional (with `envvar="DATABASE_URL"`), so that a
missing URL reaches `database.check_reachable` and its `just compose-up` hint
instead of Typer's "Missing option" (Requirement 10.2); `--worldpop-year`
defaults to `None`, leaving `bna`'s own default; and
`COUNTRY CITY REGION FIPS_CODE` are optional arguments. `run` and `clean`
delegate to `runner.py` and `trees.py`; every error they raise
(`runner.BenchErrors`), and every `OSError` of `compare`, `run` and `clean`, is
printed to standard error with exit code 2. The console script is `main.main`,
which runs the Typer app and turns any other exception into its traceback and
exit code 2, so that a crash never exits with 1 ("differs"). The exit code of a
report is `report.exit_code(...)` (Data Models). Both `compare` and `run` print
their report with `display.print_report` and its `--format` (Requirements 3.6,
3.8).

### `display.py`: printing the report

```python
class Format(enum.StrEnum):          # auto, rich, markdown
def resolve(chosen: Format, *, terminal: bool) -> Format
def print_report(markdown: str, chosen: Format, stream: IO[str] | None = None) -> None
```

The report is always built as Markdown by `report.render_markdown`; `display`
only decides how it reaches standard output. `auto` resolves to `rich` when
standard output is a terminal (`isatty()`) and to `markdown` otherwise, so that
`| mdcat`, `| glow -` and `> report.md` get the Markdown. `markdown` writes it
as is; `rich` renders it with `rich.markdown.Markdown` on a
`Console(force_terminal=True)`, so that a forced `--format rich` keeps its
colours through `| less -R` (Rich still honours `NO_COLOR`). Rich is imported
lazily and is already installed with Typer; the member declares it because it
imports it. `report.md` in the run's folder is always Markdown.

### `runner.py`: the run

```python
@dataclass(frozen=True)
class Request: ...    # the command line: refs, city or cities file, options
@dataclass(frozen=True)
class Plan: ...       # a checked request: repo, commits, cities, work dir, URL, timer

def preflight(request: Request, cwd: Path | None = None) -> Plan
def execute(plan: Plan, progress: Callable[[str], None]) -> RunReport
def run_city(plan, city, bna, run_dir, options) -> CityResult
```

- `preflight` runs the checks in the order of the Architecture diagram and
  raises on the first failure, before any tree exists (Correctness Property 9).
  It chooses the timer only when `--runs` ≥ 2.
- `execute` creates the run folder, builds both trees (logging to
  `<run>/trees.log`), configures the database and reads its settings, then calls
  `run_city` for each city, and writes `report.md` and `report.json` into the
  run folder. Progress messages go to standard error.
- `run_city` never raises: a failing `prepare`, analysis or timing becomes the
  city's `failure` or `timing_failure`, with its log path, and the next city
  runs (Requirement 8.4).

### `rules.py`: normalisation rules

Constants only, no logic beyond lookups:

```python
DEFAULT_TOLERANCE: Final = 1e-9
IGNORED_COLUMNS: Final = frozenset({"tdg_id"})
NOT_COMPARED_SUFFIXES: Final = frozenset({".shp", ".shx", ".dbf", ".prj", ".cpg"})

@dataclass(frozen=True)
class FileRule:
    key: tuple[str, ...] = ()            # natural key; () = compare as multiset
    set_columns: frozenset[str] = frozenset()

FILE_RULES: Final[Mapping[str, FileRule]]
```

Initial `FILE_RULES`, from the spike's prototype (§4) and the destination keys
it lacked (§5.5):

| File                                                  | Key                                    | Set-like columns |
| ----------------------------------------------------- | -------------------------------------- | ---------------- |
| `neighborhood_ways.geojson`                           | `road_id`                              | —                |
| `neighborhood_census_blocks.geojson`                  | `geoid20`                              | `road_ids`       |
| `neighborhood_ways_intersections.geojson`             | `int_id`                               | —                |
| `neighborhood_boundary.geojson`                       | `gid`                                  | —                |
| `neighborhood_{colleges,…,universities}.geojson` (13) | `id`                                   | `blockid20`      |
| `neighborhood_connected_census_blocks.csv`            | `source_blockid20`, `target_blockid20` | —                |
| `neighborhood_overall_scores.csv`                     | `score_id`                             | —                |
| `neighborhood_score_inputs.csv`                       | `id`                                   | —                |
| `mileage.csv`                                         | `feature_type`                         | —                |
| `residential_speed_limit.csv`                         | `state_fips_code`, `city_fips_code`    | —                |

A file without a rule, or whose key columns are missing, is compared as a
multiset of normalised rows (Requirement 2.2).

### `compare.py`: the comparator

Standard library only.

```python
def compare_folders(baseline: Path, candidate: Path, tolerance: float) -> FolderComparison
def compare_file(name: str, baseline: list[Row], candidate: list[Row],
                 rule: FileRule, tolerance: float) -> FileComparison
def load_rows(path: Path) -> list[Row]          # CSV or GeoJSON; raises ParseError
def normalise(value: object, *, set_like: bool) -> object
def values_equal(a: object, b: object, tolerance: float) -> bool
def compare_scores(baseline: list[Row], candidate: list[Row], tolerance: float)
    -> list[ScoreChange] | None                  # None when either file is missing
```

- `load_rows`: a CSV row is a `dict[str, str]` from `csv.DictReader`; a GeoJSON
  feature becomes its `properties` plus a `__geometry__` entry holding the
  `geometry` object.
- `normalise`: an empty CSV string becomes `None`; an integer string without
  leading zeros becomes an `int`; a digit string with a leading zero (a code
  such as `06`) stays a string; any other decimal string becomes a `float`; a
  list becomes a tuple, sorted when `set_like`; a dict becomes a sorted tuple of
  items (so geometries compare exactly, by value).
- `values_equal`: two integers compare with `==`, since a relative tolerance
  would let large identifiers that differ (OSM ids, block ids) pass as equal;
  two other numbers are equal when
  `math.isclose(a, b, rel_tol=tolerance, abs_tol=tolerance)`; anything else
  compares with `==`.
- Columns: the union of both sides' columns, minus `IGNORED_COLUMNS`. Columns
  present on one side only are reported and not compared cell by cell.
- Scores: `neighborhood_overall_scores.csv`, keyed by `score_id`, value
  `score_normalized`, compared with the same tolerance.

### `report.py`: data model and rendering

The dataclasses of Data Models, plus:

```python
def render_markdown(report: CompareReport | RunReport) -> str
def to_json(report: CompareReport | RunReport) -> str   # dataclasses.asdict + json.dumps
def exit_code(report: CompareReport | RunReport) -> int # 0, 1 or 2
```

The Markdown follows the layout the team chose among three prototypes
(2026-12-06): the answer first, the detail after, the environment last.

1. **Title and headline**:
   ``# bna-bench: `<candidate>` (abc1234) vs `main` (def5678)``, then one line:
   `✅`, "The candidate changed no result in the compared files." and the count
   of `SAME` cities ("3 of 3 cities `SAME`.") when the exit code is 0
   (Requirement 3.5), otherwise the count of cities that differ (or "no city
   differs"), failed, failed to time, and are `SAME`, such as "💥 **1 of 3
   cities differs**, **1 failed**, 1 `SAME`." (Requirement 8.3). Warnings
   (hyperfine missing) follow.
2. **Overview**: one row per city (Requirement 8.3): verdict with its icon, the
   overall score change, the number of files that are not `SAME`, and, when
   timed, the candidate's change in each order.
3. **One section per city**, those that are not `SAME` first. A failed city
   shows its failure and log path. A compared city shows:
   - its **Scores**: a table of every changed score with both values and the
     change, or "Unchanged.";
   - its **Files**: one heading per file that is not `SAME`, with its verdict,
     its rows on each side and only on one side, the columns found on one side
     only, and a table with, per changed column, the number of changed rows and
     one example (key, baseline value, candidate value);
   - the `SAME` files on one line, with their rows;
   - the files not compared, the Shapefile parts grouped by layer.

   A city whose files are all `SAME` gets one sentence and the same one-line
   list.

4. **Timing**: the timer, the stage, the runs, and one row per city and order
   (mean ± σ, change); no verdict.
5. **Run details**: both refs with their full commit hashes, the start time, the
   options as a sentence, the tolerance, the run folder and the shared inputs
   folder.
6. **Database settings**, last: they matter for the timings but are an
   environment detail, and go away with v5. A warning line counts the settings
   not in effect (and, when timed, says the timings do not reflect a tuned
   database), then a table of every setting written, with its written value,
   value in effect and status, `⚠️` before any status other than `applied`
   (Requirements 10.5, 10.6).

The `compare` report uses the same blocks for its one folder: title, headline,
both folders and the tolerance, then Scores and Files as `##` sections.

Values in the tables are written by `show_pair`: floats get 4 significant
digits, or more until the two sides differ, so that a change never looks like
`0.1576 → 0.1576`; the JSON report keeps every digit. Other values are shortened
to 60 characters, except the example key, which is how a reviewer finds the row
and is never shortened.

### `cities.py`: the corpus

```python
@dataclass(frozen=True)
class City:
    country: str
    city: str
    region: str | None
    fips_code: str          # "0" for non-US cities, like bna.cli.common

    @property
    def slug(self) -> str   # analysis.osmnx_query(country, city, region)[2]

def read_cities(csv_file: Path) -> list[City]   # raises CitiesError
```

`read_cities` reads with `csv.DictReader`, requires `country`, `region`, `city`
and `fips_code`, and ignores other columns (the `integration/e2e-cities-*.csv`
files have `test_size`, `issues`, `prs`, `reason`). An empty `region` falls back
to the country, as in `packages/batch/src/bna/batch/main.py`. `make_city`
normalises the country with `bna.lib.utils.normalize_country_name`, as
`bna prepare` does, so that `usa` and `us` give the `united-states` slug of the
folder `bna prepare` fills.

### `workdir.py`: the work directory and run folders

```python
INPUTS = "inputs"                    # the folder of the prepared inputs
def default_work_dir() -> Path       # platformdirs.user_cache_path("bna-bench")
def check_outside(work_dir: Path, repo_root: Path) -> None   # raises WorkDirError
def new_run_dir(work_dir: Path, baseline: Commit, candidate: Commit,
                started: datetime) -> Path                  # raises WorkDirError
```

Layout:

```text
<work-dir>/
├── trees/<sha>/                    one detached worktree per commit, with .venv/
├── trees/<sha>.ready               written after a successful uv sync
├── inputs/<years>/<city-slug>/     prepared inputs, shared by every run with the
│                                   same --lodes-year and --worldpop-year
│                                   (`default` when neither is given)
└── runs/<YYYYmmdd-HHMMSS>-<base7>-<cand7>/
    ├── report.md, report.json
    └── <city-slug>/
        ├── baseline/, candidate/   exports (bna export local-custom)
        ├── prepare.log, baseline.log, candidate.log
        └── timing-{ab,ba}-{baseline,candidate}.json   (hyperfine only)
```

`check_outside` resolves both paths and fails when the work directory is the
repository root or below it (Requirement 6.6). `preflight` makes the work
directory absolute first (and `--work-dir` has `resolve_path=True`): every
command runs from a tree or the repository, where a relative path would point
elsewhere, and a relative executable is looked up from the subprocess's own
working directory.

Downloads are not in the work directory: `bna prepare` keeps them in `bna`'s own
user cache (`~/Library/Caches/brokenspoke-analyzer` on macOS), shared with every
other use of `bna`, and `uv sync` uses `uv`'s cache; `clean` leaves both alone
(Requirement 10.7). A city's prepared inputs (514 MB for Santa Rosa, mostly
copies of cached downloads) are kept once per input options, not once per run.

### `trees.py`: refs and worktrees

```python
@dataclass(frozen=True)
class Commit:
    ref: str
    sha: str

def repo_root(cwd: Path | None = None) -> Path            # git rev-parse --show-toplevel
def resolve(ref: str, repo: Path) -> Commit               # git rev-parse --verify --quiet <ref>^{commit}
def check_ancestor(baseline: Commit, candidate: Commit, repo: Path) -> None  # git merge-base --is-ancestor
def ensure_tree(commit: Commit, work_dir: Path, repo: Path, log: Path) -> Path  # the tree's bna executable
def check_work_dir(work_dir: Path) -> None                 # refuse a folder holding anything else
def clean(work_dir: Path, repo: Path) -> None
```

- `ensure_tree`: if `trees/<sha>.ready` exists, reuse the tree (Requirement
  6.3). Otherwise remove any leftover `trees/<sha>`
  (`git worktree remove --force`, then `git worktree prune`), run
  `git worktree add --detach trees/<sha> <sha>`, then
  `uv sync --frozen --all-packages` with the tree as working directory and
  `VIRTUAL_ENV` removed from the environment, and write `trees/<sha>.ready`
  last. The marker sits next to the tree, not inside it, so that
  `git worktree remove` never meets an untracked file it would refuse.
- `clean`: `git worktree remove --force` every `trees/<sha>` directory, then
  `git worktree prune`, then delete the work directory. It only touches
  worktrees under `<work-dir>/trees/`.
- The `clean` command then prints the report of `bna cache clean`
  (`bna.cli.common.echo_cleaning_report`): the number of entries of the work
  directory and the space they took, measured before removing them. `--dry-run`
  checks the folder (`check_work_dir`) and prints that report under a preview
  header without removing anything; `--quiet` prints no report.
- No function runs `git checkout`, `git stash` or anything else on the user's
  working tree (Requirement 6.2), and none fetches (Requirement 5.3).

### `database.py`: connection, configuration, settings

```python
def check_reachable(database_url: str | None) -> None  # SELECT 1; raises DatabaseError
def configure(database_url: str, cores: int, memory_mb: int) -> None
def settings_snapshot(database_url: str) -> tuple[Setting, ...] | None
def setting_status(written: str, in_effect: str, unit: str | None, *,
                   restart_needed: bool) -> SettingStatus
```

- `check_reachable` uses `dbcore.create_psycopg_engine`; its error message
  suggests `just compose-up` (Requirement 10.2).
- `configure` calls `dbcore.configure_db(engine, cores, memory_mb, pguser)`, the
  function behind `bna configure custom`, with the user of `DATABASE_URL`
  (Requirement 10.4). It does not reload or restart the server (#1331).
- `settings_snapshot` reads what was written and what is in effect, without a
  list of settings in code:

  ```sql
  SELECT f.name, f.setting AS written, s.setting AS in_effect, s.unit,
         s.context, s.pending_restart, current_setting(f.name) AS shown
  FROM pg_file_settings AS f
  INNER JOIN pg_settings AS s USING (name)
  WHERE f.sourcefile LIKE '%postgresql.auto.conf'
  ORDER BY f.name
  ```

- `setting_status` converts the written value to the setting's unit before
  comparing (`32MB` against `4096` with unit `kB`; `1024MB` against `16384` with
  unit `8kB`; time units likewise). A written `-1` is PostgreSQL's "auto-tune"
  sentinel (`wal_buffers`) and counts as applied. The status is one of
  `applied`, `not applied` (differs, a reload would apply it) or
  `waiting for a restart` (differs, and `restart_needed`: the setting's
  `context` is `postmaster`, or `pending_restart` is set). `pending_restart`
  alone is not enough: PostgreSQL only sets it when the server reloads, so a
  `shared_buffers` written but never reloaded shows `pending_restart = false`.
- The report shows `shown` (`current_setting`, such as `4MB`) as the value in
  effect, the way the server reports it; the comparison uses `in_effect`, in the
  setting's unit.
- If the query fails (a user without `pg_read_all_settings`), the report says
  the settings could not be read, and the run goes on.

### `pipeline.py`: the analysis in each tree

```python
def prepare(bna: Path, city: City, data_dir: Path, options: AnalysisOptions, log: Path) -> int
def analyse(bna: Path, city: City, data_dir: Path, export_dir: Path,
            options: AnalysisOptions, log: Path) -> int
def import_command(bna: Path, city: City, data_dir: Path, options: AnalysisOptions) -> list[str]
def compute_command(bna: Path, city: City, data_dir: Path, options: AnalysisOptions) -> list[str]
def export_command(bna: Path, export_dir: Path) -> list[str]
def reset_command(bna: Path) -> list[str]
```

- `prepare` runs, once per city,

  ```text
  bna prepare --data-dir <work-dir>/inputs/<years> \
      <country> <city> <region> <fips_code>
  ```

  with the baseline tree, plus `--lodes-year` and `--worldpop-year` when given
  (Requirement 7.3, 7.4). `shared_data_dir(work_dir, options)` names the folder.
  `bna prepare` copies a file from its cache only when the data folder lacks it,
  so a later run of the same city copies nothing and only repeats the cheap
  steps (clipping the OSM extract); a prepare that failed half-way is completed
  by the next one.

- `AnalysisOptions` carries what both trees share: the database URL,
  `lodes_year`, `worldpop_year` and `with_parts`.
- `analyse` runs, in one tree: `bna configure reset`,
  `bna import all --data-dir <inputs>/<slug> …`,
  `bna compute --data-dir <inputs>/<slug> … [--with-parts …]`,
  `bna export local-custom <export_dir>`. It stops at the first non-zero exit
  and returns it.
- It does not call `bna run`: `bna run` would run `prepare` again with each
  tree's own code, which could rewrite the shared inputs (Requirement 7.3). That
  the chain gives the same exports as `bna run` is checked once, as an
  acceptance task.
- Every call runs with the tree as working directory, `DATABASE_URL` set, and
  output appended to the given log file.

### `timing.py`: the timers

```python
@dataclass(frozen=True)
class Job:                           # what to time in one tree
    prepare: str                     # shell string, untimed
    command: Sequence[str] | str     # one process, or a shell string
    cwd: Path; env: Mapping[str, str]; log: Path; export: Path

class Timer(Protocol):
    name: str
    warning: str | None              # shown once in the report
    def time(self, job: Job, runs: int) -> list[float]   # seconds per timed run; raises TimingError

class HyperfineTimer: ...   # name = "hyperfine"
class PerfCounterTimer: ... # name = "built-in (time.perf_counter)"

def select_timer() -> HyperfineTimer | PerfCounterTimer  # shutil.which; the fallback carries the warning
def summarise(seconds: Sequence[float]) -> Timing        # mean, sample stdev, n
def time_city(trees, city, city_dir, options, *, timer, runs, full_pipeline)
    -> tuple[OrderTiming, ...]                           # A-B then B-A
```

- Protocol, for each order (A-B, then B-A) and each tree in that order: one
  untimed warm-up run, then `runs` timed runs; each run, warm-up included, is
  preceded by the untimed preparation. All runs of one tree come before the
  other's, as hyperfine does.
- Compute stage (default): preparation =
  `bna configure reset && bna import all …`; timed command = `bna compute …`.
- Full pipeline (`--full-pipeline`): preparation = `bna configure reset`; timed
  command =
  `bna import all … && bna compute … && bna export local-custom <scratch>`.
  `prepare` stays out, because its inputs are shared and already prepared
  (Requirement 7.3).
- `HyperfineTimer` runs, once per tree and per order,

  ```text
  hyperfine -N|-S --warmup 1 --runs <n> --show-output \
      --prepare <prep> --export-json <file> <command>
  ```

  `-N` when the command is a single process, `-S` when it is a shell string
  (hyperfine 2.0 refuses unquoted `&&` without one of them). The preparation
  always runs through the shell. `--show-output` keeps `bna`'s output in
  `timing.log`, so a failure can be read there. It reads
  `results[0].measurements[].time_wall_clock.value` (hyperfine 2.0 layout).

- `PerfCounterTimer` runs the preparation and the command with `process.run` and
  measures the command with `time.perf_counter()`.
- `summarise` is the only place statistics are computed, for both timers, so
  their figures are comparable. The relative difference is
  `candidate.mean / baseline.mean - 1`, per order. No label is attached
  (Requirement 9.7).

### `process.py`: subprocess helper

```python
def run(args: Sequence[str] | str, *, cwd: Path, log: Path | None,
        env: Mapping[str, str]) -> int              # a string runs through the shell
def capture(args: Sequence[str], *, cwd: Path) -> str   # for git queries; raises ProcessError
def environment(overrides: Mapping[str, str] | None = None,
                remove: Sequence[str] = ()) -> dict[str, str]
```

`run` appends to the log the command (after `$`) and then its output, and
returns 127 when the command cannot be started; `None` as the log discards the
output. Errors raised by the other modules (`CitiesError`, `WorkDirError`,
`TreeError`, `DatabaseError`) all name what failed; `main.py` turns them into a
message on standard error and exit code 2.

## Data Models

All in `report.py`, as frozen dataclasses, serialised with `dataclasses.asdict`.

```python
class Verdict(StrEnum): SAME, DIFFERS, MISSING, ERROR

@dataclass(frozen=True)
class CellExample:   key: tuple[str, ...]; baseline: object; candidate: object

@dataclass(frozen=True)
class FileComparison:
    name: str
    verdict: Verdict
    rows: tuple[int, int]                        # baseline, candidate
    only_baseline: int = 0
    only_candidate: int = 0
    columns_only_baseline: tuple[str, ...] = ()
    columns_only_candidate: tuple[str, ...] = ()
    changed_cells: Mapping[str, int] = {}        # column → count
    examples: Mapping[str, CellExample] = {}
    only_in: str | None = None                   # MISSING: "baseline" | "candidate", the side that has it
                                                 # (rows then counts that side's rows; an unreadable one is ERROR)
    error: str | None = None
    unkeyed: str | None = None                   # why the rows were compared as multisets

@dataclass(frozen=True)
class ScoreChange:   score_id: str; baseline: float | None; candidate: float | None

@dataclass(frozen=True)
class FolderComparison:
    files: tuple[FileComparison, ...]
    not_compared: tuple[str, ...]                # Shapefile parts, both folders
    scores: tuple[ScoreChange, ...] | None       # None: no scores file on a side

@dataclass(frozen=True)
class CompareReport:  baseline: str; candidate: str; tolerance: float; result: FolderComparison

@dataclass(frozen=True)
class Timing:        mean: float; stdev: float; runs: int
@dataclass(frozen=True)
class OrderTiming:   order: str; baseline: Timing; candidate: Timing; relative: float

@dataclass(frozen=True)
class Setting:       name: str; written: str; in_effect: str; status: str   # in_effect carries its unit

@dataclass(frozen=True)
class CityResult:
    city: City
    comparison: FolderComparison | None
    failure: str | None                          # message and log path
    timings: tuple[OrderTiming, ...] = ()
    timing_failure: str | None = None            # message and log path

@dataclass(frozen=True)
class RunReport:
    baseline: Commit
    candidate: Commit
    started: str                                 # ISO 8601
    run_dir: str                                 # the run folder
    tolerance: float
    options: Mapping[str, object]                # runs, full_pipeline, lodes_year, …
    timer: str | None                            # None when --runs is 1
    settings: tuple[Setting, ...] | None         # None: could not be read
    warnings: tuple[str, ...]
    cities: tuple[CityResult, ...]
    inputs_dir: str = ""                         # the shared inputs folder
```

`exit_code`: 2 if any file is `ERROR` or any city has a `failure` or a
`timing_failure`; else 1 if any file is `DIFFERS` or `MISSING`; else 0
(Requirement 4).

## Correctness Properties

1. **Reflexivity**: `compare_folders(a, a)` reports every compared file `SAME`
   and exits 0.
2. **Symmetry**: swapping the folders keeps every verdict and swaps
   `only_baseline`/`only_candidate`, `columns_only_*` and the example values.
3. **Order independence**: permuting the rows of any file, or the elements of a
   set-like column, does not change the result.
4. **Tolerance**: two numbers within the tolerance, unless both are integers,
   never count as a changed cell; with tolerance 0, any difference does. Two
   integers that differ always do.
5. **Ignored columns never matter**: changing `tdg_id` alone gives `SAME`.
6. **Exit code agrees with the report**: 0 if and only if the summary says the
   candidate changed no result; 2 whenever an error or failure is listed.
7. **The working tree is untouched**: `git status` and `HEAD` of the user's
   repository are the same before and after `run` and `clean`; the bench only
   adds and removes worktrees under `<work-dir>/trees/`.
8. **Same inputs**: within a run, each city's inputs are prepared once, and both
   trees read the same inputs folder.
9. **Preflight before side effects**: every check of Requirements 5.4, 5.5, 7.5,
   7.6, 6.6 and 10.2 happens before the first worktree is created.
10. **No timing verdict**: the report never contains "faster", "slower" or
    "significant".
11. **Same protocol for both timers**: same number of warm-up and timed runs,
    same orders, same untimed preparation; statistics computed by `summarise`
    only.

## Error Handling

| Condition                                                     | Response                                                                   | Exit |
| ------------------------------------------------------------- | -------------------------------------------------------------------------- | ---- |
| `compare`: a folder is missing or not a directory             | Error naming the folder, no report                                         | 2    |
| `compare`: a file cannot be parsed                            | File verdict `ERROR` with the message; other files compared                | 2    |
| `compare`: neither folder holds a CSV or GeoJSON file         | Error naming both folders, no report                                       | 2    |
| `run`: neither tree exported a CSV or GeoJSON file for a city | City recorded as failed, naming both logs; next city                       | 2    |
| `run`: a ref does not resolve                                 | Error naming the ref, before any tree                                      | 2    |
| `run`: baseline is not an ancestor of the candidate           | Error: rebase on or merge the baseline, before any tree                    | 2    |
| `run`: no city and no `--cities`, or both                     | Error pointing to `integration/e2e-cities-*.csv`, before any tree          | 2    |
| `run`: cities file missing or lacks a column                  | Error naming the file and the column, before any tree                      | 2    |
| `run`: work directory inside the repository                   | Error explaining that linters would process the trees, before any tree     | 2    |
| `run`: `DATABASE_URL` unset or database unreachable           | Error suggesting `just compose-up`, before any tree                        | 2    |
| `run`: `uv` not on `PATH`                                     | Error, before any tree                                                     | 2    |
| `run`: `hyperfine` not on `PATH` and `--runs` ≥ 2             | One warning; built-in timer used; the report names it                      | —    |
| `run`: `git worktree add` or `uv sync` fails                  | Error naming the ref; no `.ready` marker, so the tree is rebuilt next time | 2    |
| `run`: settings cannot be read                                | Warning in the report; run goes on                                         | —    |
| `run`: a setting written differs from the one in effect       | Warning per setting (written, in effect, status); run goes on              | —    |
| `run`: `prepare` or a stage fails for a city, on either tree  | City recorded as failed with its log path; next city                       | 2    |
| `run`: a timed run fails                                      | City's timing recorded as failed with its log path; next city              | 2    |
| `clean`: a worktree cannot be removed                         | Error naming it; the rest of the work directory is kept                    | 2    |
| `clean`: a folder cannot be deleted (permissions)             | Error naming it                                                            | 2    |
| `clean`: the folder holds files that are not the bench's      | Error naming them; nothing is removed                                      | 2    |

Errors are printed to standard error; the report, when there is one, goes to
standard output.

## Integration

- **Workspace** (`CLAUDE.md`, "Adding a new tool"): add `packages/bench` to
  `[tool.uv.workspace] members`, `bna-bench = { workspace = true }` to the root
  `[tool.uv.sources]`, `"bna-bench"` to `[dependency-groups] dev`, and its
  `src`/`tests` to `testpaths`, ruff `src` and ty `root` in the root
  `pyproject.toml`. In the `justfile`, add `bench_pkg` to `src_dirs` and
  `test_dirs`, and `--cov=bna.bench` to `test`. `utils/check_wheels.py`
  discovers members by itself.
- **Member `pyproject.toml`**: modelled on `packages/batch/pyproject.toml`
  (dynamic version from `../../VERSION`, `packages = ["src/bna"]`,
  `requires-python = "~=3.15.0"`, xdoctest in `addopts`), with
  `[project.scripts] bna-bench = "bna.bench.main:main"`.
- **Library and CLI**: only public helpers are used: `bna.cli.common` (option
  types, `version_callback`), `bna.lib.core.analysis.osmnx_query`,
  `bna.lib.database.dbcore` (`create_psycopg_engine`, `configure_db`). Nothing
  in `bna-lib` or `bna-cli` changes, and neither depends on `bna-bench`.
- **#1330** (deterministic exports): independent. The rules keep `tdg_id`
  ignored and the set-like columns, so that exports made before #1330 still
  compare cleanly.
- **#1331** (`bna configure` does not reload): independent; the bench only
  reports the settings in effect.
- **Documentation**: `CLAUDE.md` lists the members and their purpose; add
  `packages/bench/`. A page on the documentation website (`docs/`) is out of
  scope and comes in a later pull request.

## Testing Strategy

Unit tests under `packages/bench/tests/`, mirroring the modules
(`test_compare.py`, `test_rules.py`, `test_report.py`, `test_cities.py`,
`test_workdir.py`, `test_trees.py`, `test_database.py`, `test_pipeline.py`,
`test_timing.py`, `test_process.py`, `test_display.py`, `test_main.py`; fixtures
such as a trimmed hyperfine JSON export in `packages/bench/tests/fixtures/`),
run by `just test` with `--cov=bna.bench`. Doctests (xdoctest) for the happy
path of pure helpers (`normalise`, `values_equal`, `setting_status`,
`summarise`).

- **Comparator**: small export folders written to `tmp_path` by a fixture helper
  (a few CSV rows and GeoJSON features). One test per Correctness Property 1–5,
  plus: missing file, extra column, unparsable file, file without a rule
  (multiset), scores unchanged and changed, Shapefile parts listed as not
  compared.
- **Git and trees**: a throwaway repository created with `git init` in
  `tmp_path` (works in the sandbox): ref resolution, the ancestor check both
  ways, tree creation, reuse when `.ready` exists, rebuild when it does not,
  `clean`, and Correctness Property 7 (`git status --porcelain` and `HEAD`
  unchanged). `uv sync` is replaced by a stub through `process.run`.
- **Work directory**: default path, refusal of a path inside the repository, run
  folder naming.
- **Database**: `setting_status` against rows captured from PostgreSQL 18.1 (the
  `pg_file_settings` join above, before and after `pg_reload_conf()`), including
  `8kB` units, `-1` and `pending_restart`. `check_reachable` and
  `settings_snapshot` with the engine mocked.
- **Pipeline**: the command lines built for a US city, a non-US city and a city
  with spaces, accents and apostrophes in its name (from
  `integration/e2e-cities-XS.csv`); `analyse` stops at the first failing stage
  (`process.run` mocked).
- **Timing**: `summarise`; parsing a hyperfine 2.0 JSON export (trimmed from a
  real one); `select_timer` with and without hyperfine on `PATH` (warning once);
  the order and count of calls both timers make (`process.run` mocked), which
  checks Correctness Property 11.
- **Display**: `resolve` for each format on and off a terminal; Markdown written
  as is; Rich rendering on a fake terminal, forced into a pipe, and under
  `NO_COLOR`. `CliRunner`'s output is not a terminal, so the other command-line
  tests read Markdown.
- **Command line**: `CliRunner` for `--version`, `--format` on `compare` and
  `run` (with `report.md` still Markdown), the argument rules (city vs
  `--cities`), exit codes, and that every preflight error happens before
  `ensure_tree` is called (Correctness Property 9).
- **Acceptance** (manual, against the database started with `just compose-up`,
  recorded in the pull request):
  1. Two runs of the same commit on Santa Rosa, NM: `SAME`, exit 0.
  2. `bna run` and the bench's chain on the same commit and city give `SAME`
     exports (the chain is faithful).
  3. #1318 rebased on `main`, on the XS corpus: `SAME`.
  4. #1107 rebased on `main`, on a city whose OSM data holds the tags it reads
     (Northfield, MN): `DIFFERS`, localised to the columns the change reaches.
  5. `--runs 3` on Santa Rosa with hyperfine, then with hyperfine hidden from
     `PATH`: both reports have the same shape, the second names the built-in
     timer.

## Deployment Considerations

- **Requirements at run time**: `git` (with `worktree remove`, git ≥ 2.17), `uv`
  on `PATH`, a PostgreSQL/PostGIS database at `DATABASE_URL` started by a person
  (`just compose-up`), and optionally `hyperfine` (2.0 JSON layout).
- **Disk**: each tree is a full checkout plus a virtual environment (813 MB),
  each city's prepared inputs are kept once (514 MB for Santa Rosa), and each
  run keeps only its exports and logs (about 5 MB per city); `bna-bench clean`
  frees all three. Downloads stay in `bna`'s cache and packages in `uv`'s. The
  default work directory is under the user cache directory
  (`~/Library/Caches/bna-bench` on macOS, writable in the nono sandbox).
- **Serial runs only**: two runs against the same database would reset each
  other's tables. There is no lock; the help text says to run one bench at a
  time per database (out of scope in `requirements.md`).
- **Branches**: a person fetches the branches, or rebases a pull request on
  `main`, outside the sandbox before running the bench.
- No environment variables of its own; no migration.

## Dependencies

- `bna-lib` and `bna-cli`, workspace sources, unversioned (team decision).
- `typer>=0.29.2,<0.30`, as the other members.
- `rich>=15.0.0,<16`, as `bna-cli` and `bna-cache-warmer` (already installed
  with Typer), to render the report on a terminal.
- `platformdirs>=4.14.0` (imported directly for the default work directory;
  already a `bna-lib` dependency).
- `sqlalchemy` only through `bna-lib`'s engine helper; if `database.py` imports
  `sqlalchemy.text` directly, declare `sqlalchemy>=2.1.6,<3` in the member.
- External tools: `git`, `uv`; `hyperfine` optional.
- No other third-party library: the comparator, the built-in timer and the
  statistics use the standard library (`csv`, `json`, `math`, `statistics`,
  `time`, `shlex`, `subprocess`).
