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
once with the baseline tree, runs `bna import all`, `bna compute` and
`bna export local-custom` in each tree, and compares the two exports. When
`--runs` is 2 or more, it then times each tree in both orders, with hyperfine
when it is installed and with `time.perf_counter` otherwise, under the same
protocol. The report records the refs, cities, verdicts, timings and the
database settings in effect, as Markdown on standard output and as JSON.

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
   ├─ render_markdown → stdout   │      trees.ensure_tree(baseline), ensure_tree(candidate)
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

bna-bench clean [--work-dir PATH]
```

`--lodes-year`, `--worldpop-year`, `--with-parts` and `--database-url` reuse the
`Annotated` types of `bna.cli.common` (`LODESYear`, `WorldPopYear`,
`ComputeParts`, `DatabaseURL`), and `COUNTRY CITY REGION FIPS_CODE` reuse
`Country`, `City`, `Region`, `FIPSCode` (made optional here). The exit code is
`report.exit_code(...)` (Data Models).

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
- `normalise`: an empty CSV string becomes `None`; a string that parses as a
  float becomes a `float`; a list becomes a tuple, sorted when `set_like`; a
  dict becomes a sorted tuple of items (so geometries compare exactly, by
  value).
- `values_equal`: two numbers are equal when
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

Markdown sketch of a `run` report:

```markdown
# bna-bench: <candidate> (abc1234) vs main (def5678)

Summary: 3 cities SAME, 1 DIFFERS, 0 failed.

## Database settings

| Setting  | Written | In effect | Status                        |
| -------- | ------- | --------- | ----------------------------- |
| work_mem | 32MB    | 4MB       | ⚠️ not applied (not reloaded) |

## santa rosa, new mexico, united states: DIFFERS

| File                      | Verdict | Rows      | Only baseline | Only candidate | Changed cells        |
| ------------------------- | ------- | --------- | ------------- | -------------- | -------------------- |
| neighborhood_ways.geojson | DIFFERS | 648 → 648 | 0             | 0              | ft_seg_stress: 375 … |

- e.g. `ft_seg_stress` @ `road_id=365`: 3 → 1

Scores: overall_score 18.51 → 36.81, …

Not compared: neighborhood_ways.dbf, …

## Timing (hyperfine, compute stage, 5 runs + 1 warm-up)

| City       | Order | Baseline      | Candidate     | Candidate vs baseline |
| ---------- | ----- | ------------- | ------------- | --------------------- |
| santa rosa | A-B   | 5.42 ± 0.14 s | 5.58 ± 0.13 s | +2.9 %                |
| santa rosa | B-A   | …             | …             | …                     |
```

When every file of every city is `SAME`, the summary line says: "The candidate
changed no result in the compared files." (Requirement 3.5).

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
to the country, as in `packages/batch/src/bna/batch/main.py`.

### `workdir.py`: the work directory and run folders

```python
def default_work_dir() -> Path       # platformdirs.user_cache_path("bna-bench")
def check_outside(work_dir: Path, repo_root: Path) -> None   # raises WorkDirError
def new_run_dir(work_dir: Path, baseline: Commit, candidate: Commit) -> Path
```

Layout:

```text
<work-dir>/
├── trees/<sha>/                    one detached worktree per commit, with .venv/
├── trees/<sha>.ready               written after a successful uv sync
└── runs/<YYYYmmdd-HHMMSS>-<base7>-<cand7>/
    ├── report.md, report.json
    └── <city-slug>/
        ├── data/                   inputs, prepared once (baseline tree)
        ├── baseline/, candidate/   exports (bna export local-custom)
        ├── prepare.log, baseline.log, candidate.log
        └── timing-{ab,ba}-{baseline,candidate}.json   (hyperfine only)
```

`check_outside` resolves both paths and fails when the work directory is the
repository root or below it (Requirement 6.6).

### `trees.py`: refs and worktrees

```python
@dataclass(frozen=True)
class Commit:
    ref: str
    sha: str

def repo_root() -> Path                                   # git rev-parse --show-toplevel
def resolve(ref: str) -> Commit                           # git rev-parse --verify --quiet <ref>^{commit}
def check_ancestor(baseline: Commit, candidate: Commit) -> None  # git merge-base --is-ancestor
def ensure_tree(commit: Commit, work_dir: Path) -> Path   # returns the tree's bna executable
def clean(work_dir: Path) -> None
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
- No function runs `git checkout`, `git stash` or anything else on the user's
  working tree (Requirement 6.2), and none fetches (Requirement 5.3).

### `database.py`: connection, configuration, settings

```python
def check_reachable(database_url: str) -> None        # SELECT 1; raises DatabaseError
def configure(database_url: str, cores: int, memory_mb: int) -> None
def settings_snapshot(database_url: str) -> list[Setting]
def setting_status(written: str, in_effect: str, unit: str | None,
                   pending_restart: bool) -> SettingStatus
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
         s.pending_restart
  FROM pg_file_settings AS f
  INNER JOIN pg_settings AS s USING (name)
  WHERE f.sourcefile LIKE '%postgresql.auto.conf'
  ORDER BY f.name
  ```

- `setting_status` converts the written value to the setting's unit before
  comparing (`32MB` against `4096` with unit `kB`; `1024MB` against `16384` with
  unit `8kB`; time units likewise). A written `-1` is PostgreSQL's "auto-tune"
  sentinel (`wal_buffers`) and counts as applied. The status is one of
  `applied`, `not applied` (differs, no restart pending: the server was not
  reloaded) or `waiting for a restart` (`pending_restart`).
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

- `prepare` runs
  `bna prepare --data-dir <city>/data <country> <city> <region> <fips_code>`
  once per city, with the baseline tree, plus `--lodes-year` and
  `--worldpop-year` when given (Requirement 7.3, 7.4).
- `analyse` runs, in one tree: `bna configure reset`,
  `bna import all --data-dir <city>/data/<slug> …`,
  `bna compute --data-dir <city>/data/<slug> … [--with-parts …]`,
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
class Timer(Protocol):
    name: str
    def time(self, prepare: str, command: list[str], runs: int, export: Path | None)
        -> list[float]                   # wall-clock seconds, one per timed run

class HyperfineTimer: ...   # name = "hyperfine"
class PerfCounterTimer: ... # name = "built-in (time.perf_counter)"

def select_timer() -> Timer          # shutil.which("hyperfine"); warns once if absent
def summarise(seconds: list[float]) -> Timing   # mean, sample stdev, n
def time_city(...) -> list[OrderTiming]          # A-B then B-A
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
- `HyperfineTimer` runs
  `hyperfine --warmup 1 --runs <n> --prepare <prep> --export-json <file> <command>`
  (with `-N` when the command is a single process), once per tree and per order,
  and reads `results[0].measurements[].time_wall_clock.value` (hyperfine 2.0
  layout).
- `PerfCounterTimer` runs the preparation and the command with `process.run` and
  measures the command with `time.perf_counter()`.
- `summarise` is the only place statistics are computed, for both timers, so
  their figures are comparable. The relative difference is
  `candidate.mean / baseline.mean - 1`, per order. No label is attached
  (Requirement 9.7).

### `process.py`: subprocess helper

```python
def run(args: list[str] | str, *, cwd: Path, log: Path | None, env: Mapping[str, str],
        shell: bool = False) -> int
def capture(args: list[str], *, cwd: Path) -> str   # for git queries; raises on failure
```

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
    missing_from: str | None = None              # "baseline" | "candidate"
    error: str | None = None

@dataclass(frozen=True)
class ScoreChange:   score_id: str; baseline: float | None; candidate: float | None

@dataclass(frozen=True)
class FolderComparison:
    files: tuple[FileComparison, ...]
    not_compared: tuple[str, ...]                # Shapefile parts, both folders
    scores: tuple[ScoreChange, ...] | None       # None: no scores file on a side

@dataclass(frozen=True)
class CompareReport:  baseline: Path; candidate: Path; tolerance: float; result: FolderComparison

@dataclass(frozen=True)
class Timing:        mean: float; stdev: float; runs: int
@dataclass(frozen=True)
class OrderTiming:   order: str; baseline: Timing; candidate: Timing; relative: float

@dataclass(frozen=True)
class Setting:       name: str; written: str; in_effect: str; unit: str | None; status: str

@dataclass(frozen=True)
class CityResult:
    city: City
    comparison: FolderComparison | None
    failure: str | None                          # message and log path
    timings: tuple[OrderTiming, ...] = ()

@dataclass(frozen=True)
class RunReport:
    baseline: Commit
    candidate: Commit
    started: str                                 # ISO 8601
    tolerance: float
    options: Mapping[str, object]                # runs, full_pipeline, lodes_year, …
    timer: str | None                            # None when --runs is 1
    settings: tuple[Setting, ...] | None         # None: could not be read
    warnings: tuple[str, ...]
    cities: tuple[CityResult, ...]
```

`exit_code`: 2 if any file is `ERROR` or any city has a `failure`; else 1 if any
file is `DIFFERS` or `MISSING`; else 0 (Requirement 4).

## Correctness Properties

1. **Reflexivity**: `compare_folders(a, a)` reports every compared file `SAME`
   and exits 0.
2. **Symmetry**: swapping the folders keeps every verdict and swaps
   `only_baseline`/`only_candidate`, `columns_only_*` and the example values.
3. **Order independence**: permuting the rows of any file, or the elements of a
   set-like column, does not change the result.
4. **Tolerance**: two numbers within the tolerance never count as a changed
   cell; with tolerance 0, any difference does.
5. **Ignored columns never matter**: changing `tdg_id` alone gives `SAME`.
6. **Exit code agrees with the report**: 0 if and only if the summary says the
   candidate changed no result; 2 whenever an error or failure is listed.
7. **The working tree is untouched**: `git status` and `HEAD` of the user's
   repository are the same before and after `run` and `clean`; the bench only
   adds and removes worktrees under `<work-dir>/trees/`.
8. **Same inputs**: within a run, each city's inputs are prepared once, and both
   trees read the same `data/` folder.
9. **Preflight before side effects**: every check of Requirements 5.4, 5.5, 7.5,
   7.6, 6.6 and 10.2 happens before the first worktree is created.
10. **No timing verdict**: the report never contains "faster", "slower" or
    "significant".
11. **Same protocol for both timers**: same number of warm-up and timed runs,
    same orders, same untimed preparation; statistics computed by `summarise`
    only.

## Error Handling

| Condition                                                    | Response                                                                   | Exit |
| ------------------------------------------------------------ | -------------------------------------------------------------------------- | ---- |
| `compare`: a folder is missing or not a directory            | Error naming the folder, no report                                         | 2    |
| `compare`: a file cannot be parsed                           | File verdict `ERROR` with the message; other files compared                | 2    |
| `run`: a ref does not resolve                                | Error naming the ref, before any tree                                      | 2    |
| `run`: baseline is not an ancestor of the candidate          | Error: rebase on or merge the baseline, before any tree                    | 2    |
| `run`: no city and no `--cities`, or both                    | Error pointing to `integration/e2e-cities-*.csv`, before any tree          | 2    |
| `run`: cities file missing or lacks a column                 | Error naming the file and the column, before any tree                      | 2    |
| `run`: work directory inside the repository                  | Error explaining that linters would process the trees, before any tree     | 2    |
| `run`: `DATABASE_URL` unset or database unreachable          | Error suggesting `just compose-up`, before any tree                        | 2    |
| `run`: `uv` not on `PATH`                                    | Error, before any tree                                                     | 2    |
| `run`: `hyperfine` not on `PATH` and `--runs` ≥ 2            | One warning; built-in timer used; the report names it                      | —    |
| `run`: `git worktree add` or `uv sync` fails                 | Error naming the ref; no `.ready` marker, so the tree is rebuilt next time | 2    |
| `run`: settings cannot be read                               | Warning in the report; run goes on                                         | —    |
| `run`: a setting written differs from the one in effect      | Warning per setting (written, in effect, status); run goes on              | —    |
| `run`: `prepare` or a stage fails for a city, on either tree | City recorded as failed with its log path; next city                       | 2    |
| `run`: a timed run fails                                     | City's timing recorded as failed with its log path; next city              | 2    |
| `clean`: a worktree cannot be removed                        | Error naming it; the rest of the work directory is kept                    | 2    |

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
  `[project.scripts] bna-bench = "bna.bench.main:app"`.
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
`test_timing.py`, `test_process.py`, `test_main.py`; fixtures such as a trimmed
hyperfine JSON export in `packages/bench/tests/data/`), run by `just test` with
`--cov=bna.bench`. Doctests (xdoctest) for the happy path of pure helpers
(`normalise`, `values_equal`, `setting_status`, `summarise`).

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
- **Command line**: `CliRunner` for `--version`, the argument rules (city vs
  `--cities`), exit codes, and that every preflight error happens before
  `ensure_tree` is called (Correctness Property 9).
- **Acceptance** (manual, against the database started with `just compose-up`,
  recorded in the pull request):
  1. Two runs of the same commit on Santa Rosa, NM: `SAME`, exit 0.
  2. `bna run` and the bench's chain on the same commit and city give `SAME`
     exports (the chain is faithful).
  3. #1318 rebased on `main`, on the XS corpus: `SAME`.
  4. #1107 rebased on `main`, on St. Louis Park, MN: `DIFFERS`, localised to
     bike infrastructure and stress columns and the scores.
  5. `--runs 3` on Santa Rosa with hyperfine, then with hyperfine hidden from
     `PATH`: both reports have the same shape, the second names the built-in
     timer.

## Deployment Considerations

- **Requirements at run time**: `git` (with `worktree remove`, git ≥ 2.17), `uv`
  on `PATH`, a PostgreSQL/PostGIS database at `DATABASE_URL` started by a person
  (`just compose-up`), and optionally `hyperfine` (2.0 JSON layout).
- **Disk**: each tree is a full checkout plus a virtual environment, and each
  run keeps its exports; `bna-bench clean` frees both. The default work
  directory is under the user cache directory (`~/Library/Caches/bna-bench` on
  macOS, writable in the nono sandbox).
- **Serial runs only**: two runs against the same database would reset each
  other's tables. There is no lock; the help text says to run one bench at a
  time per database (out of scope in `requirements.md`).
- **Branches**: a person fetches the branches, or rebases a pull request on
  `main`, outside the sandbox before running the bench.
- No environment variables of its own; no migration.

## Dependencies

- `bna-lib` and `bna-cli`, workspace sources, unversioned (team decision).
- `typer>=0.29.2,<0.30`, as the other members.
- `platformdirs>=4.14.0` (imported directly for the default work directory;
  already a `bna-lib` dependency).
- `sqlalchemy` only through `bna-lib`'s engine helper; if `database.py` imports
  `sqlalchemy.text` directly, declare `sqlalchemy>=2.1.6,<3` in the member.
- External tools: `git`, `uv`; `hyperfine` optional.
- No new third-party library: the comparator, the built-in timer and the
  statistics use the standard library (`csv`, `json`, `math`, `statistics`,
  `time`, `shlex`, `subprocess`).
