# Design Document: Independent Frontends

## Overview

Two things that the other frontends use from `bna-cli` move out of it:

- **`bna.cli.common`** is split by purpose. Its rules for the state and the FIPS
  code of a city go to `bna.lib.city_rules`, in the core library. The rest goes
  to a new workspace member, `bna-frontend`, in the modules `defaults`,
  `options`, `console`, `logs` and `errors`.
- **The code that runs a full analysis**, now spread over `bna.cli.run_with`,
  `prepare`, `configure` and `export`, goes to `bna.frontend.pipeline` and
  `bna.frontend.prepare`.

The `bna` commands keep their Typer signatures and become thin wrappers. This is
a move, not a rewrite: the bodies of the functions do not change, apart from the
names they call.

This design builds on the code as it is after `specs/0009-hide-stack-traces`
(#1429), #1438 and #1410. `configure_logging`, `run_app`, `Verbose` and
`log_level` come from the first, `console` from the second, and
`validate_region`, `resolve_fips_code` and their Typer callbacks from the third.

### Decisions

These settle the open questions of #1450:

| Question                                   | Decision                                                                                                                        |
| :----------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------ |
| Is a shared library needed?                | Yes. Typer options, `version_callback` and the logger setup have several users, and `bna-lib` may not depend on `typer`.        |
| How does `bna-batch` run an analysis?      | It calls `bna.frontend.pipeline`, in its own process. A `bna` subprocess would hide the dependency on `bna-cli`, not remove it. |
| How does `run-with` learn the verbosity?   | It reads `logs.log_level`, as spec 0009 designed. Nothing sets a variable of another module anymore.                            |
| Does the reader of cities files live here? | No. #1448 puts it in `bna.lib.cities`.                                                                                          |

And these follow from the code:

- **No alias for `bna.cli.common`.** It would be a trap: importing `log_level`
  by name copies its value, so the old name would never see `-v`.
- **The city rules go to `bna-lib`, their Typer callbacks do not.** #1410
  already separates the two: the rules raise a `ValueError`, and a callback
  turns it into a usage error.
- **The pipeline does not go to `bna-lib`**, which would then need `rich` and a
  console for its progress messages.
- **`logs`, not `logging`**: `pipeline` also needs the `logging` module of the
  standard library.

## Architecture

```text
bna-cli    bna-batch    bna-bench    bna-cache-warmer      (frontends)
   │           │            │               │
   └───────────┴─────┬──────┴───────────────┘
                     ▼
               bna-frontend         typer, rich, loguru
                     │
                     ▼
                  bna-lib           no typer, no rich
```

Every frontend also depends on `bna-lib` directly. Inside `bna-frontend`, an
arrow means "imports":

```text
pipeline ──→ prepare ──→ console, defaults
   └───────→ console, defaults, logs
options ───→ logs, and bna.lib.city_rules
errors ────→ logs ─────→ console
```

| Frontend           | Uses from `bna.frontend`                    | Calls `bna.lib.city_rules`         |
| :----------------- | :------------------------------------------ | :--------------------------------- |
| `bna-cli`          | All the modules                             | Through the callbacks of `options` |
| `bna-batch`        | `options`, `defaults`, `errors`, `pipeline` | Directly                           |
| `bna-bench`        | `options`, `console`                        | No                                 |
| `bna-cache-warmer` | `options`, `console`, `errors`              | No                                 |

## Components and Interfaces

### `packages/lib/src/bna/lib/city_rules.py`

```python
def validate_region(country: str, region: str | None) -> str | None: ...


def resolve_fips_code(country: str, region: str | None, fips_code: str) -> str: ...
```

Both functions come from `bna.cli.common` as #1410 leaves them: same body, same
doctests, same `ValueError` messages, same warning. They need nothing that
`bna-lib` does not have: `constant`, `utils`, `core.analysis` and `loguru`. Only
the parts of their docstrings that name Typer callbacks change.

They are called in two ways, which keep their different exit codes (Requirement
4.6):

- the `bna` commands call them through the callbacks of the `Region` and
  `FIPSCode` types, which turn a `ValueError` into a `typer.BadParameter`;
- `bna-batch` calls them for each row of its file, and lets the `ValueError`
  through to `run_app`.

### `packages/frontend/pyproject.toml`

Copied from `packages/cli/pyproject.toml`, without `[project.scripts]` and the
pytest markers. Dependencies: `bna-lib`, `loguru`, `rich` and `typer`, with the
version ranges that `bna-cli` has. `bna-lib` has no version, as in the other
members.

### `packages/frontend/src/bna/frontend/`

`__init__.py` holds a docstring only. It imports no submodule, so that
`bna-bench --help` does not load what `pipeline` needs. There is no
`packages/frontend/src/bna/__init__.py`.

| Module        | Holds                                                                                                                                                 | Comes from                      |
| :------------ | :---------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------ |
| `defaults.py` | The `DEFAULT_*` values, those of `bna.lib.constant` included                                                                                          | `bna.cli.common`                |
| `options.py`  | The Typer arguments and options, `ExportDirKwargs`, `export_dir_kwargs`, `version_callback`, `validate_region_from_cli`, `resolve_fips_code_from_cli` | `bna.cli.common`                |
| `console.py`  | `console`, `echo_cleaning_report`                                                                                                                     | `bna.cli.common`                |
| `logs.py`     | `log_level`, `configure_logging`                                                                                                                      | `bna.cli.common`                |
| `errors.py`   | `run_app`                                                                                                                                             | `bna.cli.common`                |
| `prepare.py`  | `prepare_city`                                                                                                                                        | `prepare_` of `bna.cli.prepare` |
| `pipeline.py` | The functions below                                                                                                                                   | Several modules of `bna.cli`    |

How the other modules read them:

- `from bna.frontend.console import console`, then `console.log(...)`. The
  object is never replaced, so importing it by name is safe.
- `from bna.frontend import logs`, then `logs.log_level`, read when the code
  runs. Never import `log_level` by name: `configure_logging` replaces it.
- `from bna.frontend import defaults, options`, then `options.Country` and
  `defaults.DEFAULT_BUFFER`.

`validate_region_from_cli` and `resolve_fips_code_from_cli` are the callbacks
that #1410 adds, without their leading underscore. They read the country, and
the region, from `ctx.params`, so `Country` and `Region` must stay eager.

`configure_logging` must pass `console` to `RichHandler`. #1438 and #1429 each
change that line, in different files, so whichever merges second has to combine
them.

### `packages/frontend/src/bna/frontend/pipeline.py`

| Function            | Comes from                   | Notes                                                      |
| :------------------ | :--------------------------- | :--------------------------------------------------------- |
| `run_analysis`      | `run_with.run_`              | `async`, keyword-only, same parameters and defaults        |
| `run_with_compose`  | body of `run_with.compose`   | Same parameters, order and defaults; returns the same path |
| `remove_containers` | `run_with.remove_containers` | Unchanged                                                  |
| `configure_docker`  | body of `configure.docker`   | Takes `database_url`                                       |
| `export_local`      | body of `export.local`       | Same parameters; returns the directory                     |
| `save_results`      | `export._local`              | No leading underscore                                      |

- Parameters have plain types (`str | None`, `int`), not the Typer types of
  `options`: these functions are not commands. `bna-lib` did the same when it
  was split (`specs/0002-uv-workspace/deviations.md`, 4).
- `run_analysis` and `run_with_compose` do not check the city. Since #1410,
  their callers do: they must pass a country from `normalize_country_name`, and
  a region and a FIPS code that follow the city rules. Their docstrings say it.
- `run_analysis` calls `prepare.prepare_city` through the module, and
  `export_local`. For S3 and R2 it calls `bna.lib.core.exporter` directly: the
  helpers `export.s3_`, `s3_custom_`, `r2_` and `r2_custom_` only forward their
  arguments to it. They stay in `bna-cli`, for its own commands.
- `run_with_compose` keeps `capture_output=logs.log_level >= logging.WARNING`,
  the error handling of `docker compose up` and the cleanup in `finally`.

### `packages/cli`

- `common.py` is gone. Each `common.X` becomes `options.X`, `defaults.X` or
  `console`. An import that was `lazy` stays `lazy`.
- `run_with.py` keeps the `compose` command, which returns
  `pipeline.run_with_compose(...)`. `run.py` calls `pipeline.run_analysis`.
- `prepare.py` keeps `prepare_cmd`, which calls `prepare_city`.
- `configure.docker`, `export.local` and `export.local_custom` call `pipeline`.
- `root.main` calls `errors.run_app`.
- `pyproject.toml`: add `bna-frontend`; remove `rich` if nothing imports it.

### The other frontends

| Member         | Code                                                                                                                                     | `pyproject.toml`                                                         |
| :------------- | :--------------------------------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------- |
| `batch`        | New imports; `run_with.compose` becomes `pipeline.run_with_compose`; `validate_region` and `resolve_fips_code` from `bna.lib.city_rules` | `bna-cli` becomes `bna-frontend`                                         |
| `bench`        | New imports                                                                                                                              | `bna-cli` becomes `bna-frontend`; `rich` stays, for the report           |
| `cache-warmer` | New imports                                                                                                                              | `bna-cli` becomes `bna-frontend`; remove `rich` if #1438 has not already |

Each change applies to `[project] dependencies` and to `[tool.uv.sources]`.

### The guard: `packages/lib/tests/test_workspace.py`

This file already compares every member with the root. It gains a table of what
is allowed, where every member not listed is a frontend:

```python
ALLOWED_MEMBERS = {
    "bna-lib": set(),
    "bna-frontend": {"bna-lib"},
}
FRONTEND_ALLOWED_MEMBERS = {"bna-lib", "bna-frontend"}
```

and two functions, which take a member's directory so that they can be tested on
a fake member in `tmp_path`:

- `forbidden_dependencies(member, members)` reads the `dependencies`, the
  `optional-dependencies`, the `[dependency-groups]` and the `[tool.uv.sources]`
  of its `pyproject.toml`. It compares normalized names, without the version or
  the extras.
- `forbidden_imports(member, members)` parses each `*.py` file of `src/` and
  `tests/` with `ast`, and walks the whole tree. It handles `import bna.x`,
  `from bna.x import y` and `from bna import x`. A bare `import bna` is allowed.

The import name of a member is the folder under its `src/bna/`. For `bna-lib`,
both functions also refuse `typer`. Imports built from strings
(`importlib.import_module`) are not detected.

### Shared configuration

| File             | Change                                                                                                                                                        |
| :--------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `pyproject.toml` | Add the member to `[tool.uv.workspace] members`, `[tool.uv.sources]`, the `dev` group, pytest `testpaths`, `[tool.ruff] src` and `[tool.ty.environment] root` |
| `uv.lock`        | Regenerated with `uv lock`                                                                                                                                    |
| `justfile`       | Add `frontend_pkg` to `src_dirs` and `test_dirs`, and `--cov=bna.frontend` to `test`                                                                          |
| `Dockerfile`     | Add `pkg/dist/bna_frontend-*-py3-none-any.whl` to the `pip install` of the members                                                                            |

`utils/check_wheels.py` and the release workflow find the members by themselves.

### Documentation

- `CLAUDE.md`:
  - the architecture: a `packages/frontend/` entry, `city_rules.py` in the
    library, and the dependencies of the other members;
  - the conventions that name `bna.cli.common`, about the `DEFAULT_*` values and
    `version_callback`;
  - the `bna-bench` acceptance check: add `packages/frontend/**` to **Applies
    to**, and replace `cli/prepare.py` by `frontend/prepare.py` in the list of
    code that the bench never runs.
- `.github/CONTRIBUTING.md`: add `packages/frontend` to the workspace layout,
  and `packages/bench`, which is missing.
- `docs/source/`: a `frontend/` folder with an `index.rst` and one page per
  module, in the style of `cli/`, listed in the main `index.rst`;
  `lib/bna.lib.city_rules.rst`; no more `cli/bna.cli.common.rst`. `conf.py` adds
  `frontend` to the members on `sys.path`.

## Data Models

None. The only state is `logs.log_level` and `console.console`.

## Correctness Properties

1. The dependencies between members form three layers: frontends, then
   `bna-frontend`, then `bna-lib`. No member depends on its own layer or on one
   above.
2. The workspace has one `log_level`, in `bna.frontend.logs`, and one
   `Console(stderr=True)`, in `bna.frontend.console`.
3. The modules of `bna-frontend` import each other without a cycle, as drawn
   above. Importing any of them but `pipeline` and `prepare` loads neither of
   these two.
4. `bna run`, `bna run-with compose` and `bna-batch` run the same
   `run_analysis`.
5. `bna-lib` holds the only copy of the city rules, and both `bna` and
   `bna-batch` apply them before the analysis starts.
6. The cleanup of `run_with_compose` runs whatever happened before, and never
   hides the error that stopped the analysis.

## Error Handling

| Error                                           | Raised by                                               | What the user sees, as today                    |
| :---------------------------------------------- | :------------------------------------------------------ | :---------------------------------------------- |
| A US city breaks the city rules, in `bna`       | `city_rules`, then converted by a callback of `options` | Usage error, exit 2                             |
| A US city breaks the city rules, in `bna-batch` | `city_rules`                                            | One line, exit 1                                |
| `docker compose up` fails                       | `run_with_compose`, after logging Docker's error        | One line, exit 1                                |
| The cleanup fails too                           | `run_with_compose`, as a warning                        | The first error, exit 1                         |
| Any other unexpected error                      | `errors.run_app`                                        | One line, or the stack trace from `-vv`, exit 1 |

`bna-bench` keeps its own `main()`, which exits with 2 (spec 0009).

## Integration

- **`specs/0009-hide-stack-traces`** must be implemented first. This feature
  moves its code and keeps its behavior. Its tests move along.
- **`specs/0008-bna-bench`**, Requirement 11.2, asks `bna-bench` to depend on
  `bna-cli`. This feature replaces that criterion. Neither specification is
  edited.
- **#1410** must be merged first too. It touches most of the files that this
  feature moves.
- **#1448** keeps `resolve_fips_code` out of its reader because the library
  could not import it. With `bna.lib.city_rules`, the reader can apply the rules
  itself. The issue should say so once this specification is approved.
- **`bna-bench` comparisons** across this change work: each tree is built with
  `uv sync --all-packages` from its own lock file.
- **Open pull requests** that import `bna.cli.common`, or edit `run_with.py` or
  `prepare.py`, will conflict. Merge the ones that are ready first.

## Testing Strategy

**Tests move with the code they cover.** No assertion changes: only imports and
the targets of `monkeypatch` do. That is the evidence for Requirement 4.

| From `packages/cli/tests/` | Moves to                                                                                                                                                                                                       | Stays                                                  |
| :------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------- |
| `test_common.py`           | City rules: `packages/lib/tests/test_city_rules.py`. Callbacks: `packages/frontend/tests/test_options.py`. Logger: `packages/frontend/tests/test_logs.py`. `run_app`: `packages/frontend/tests/test_errors.py` | Nothing                                                |
| `test_prepare.py`          | Tests of `prepare_`, with their fakes: `packages/frontend/tests/test_prepare.py`                                                                                                                               | Tests of `prepare_cmd`                                 |
| `test_run_with.py`         | Tests that call `run_` or `compose` directly: `packages/frontend/tests/test_pipeline.py`                                                                                                                       | Tests that go through `root`, such as the one for `-v` |
| `test_importer.py`         | Nothing                                                                                                                                                                                                        | All of it, with new `monkeypatch` targets              |

**New tests:**

- through the console script, `bna-batch` reports a US city that breaks the
  rules in one line and exits with 1, and warns about the FIPS code of a non-US
  city;
- `run_analysis` calls the right function of `exporter`, with the right
  arguments, for each value of `exporter.Exporter`;
- the guard, on fake members: one per kind of import and of declaration. A guard
  that only ever passes proves nothing.

**The command lines are compared with the base.** The `--help` of every command
and subcommand, with the same `COLUMNS`, must be identical before and after.

**When comparing output with the base**, ignore the file name and line number
that Rich prints at the end of a log line, such as `run_with.py:157`. They name
the module that logs, so they change when the code moves.

**Each frontend is installed alone**: in an empty virtual environment, from the
wheels of `bna-lib`, `bna-frontend` and that frontend.

**The results are compared with the base.** The `bna-bench run` check covers
`import`, `compute` and `export`, but it runs neither the branch's prepare step
nor `run_with_compose`. A second check covers both: run `bna-batch` from the
base and from the branch, and compare the two exports with `bna-bench compare`.
It needs the database, started by a person, but no access to Docker: an
executable named `docker`, first in the `PATH`, replaces it. It prints
`{"NCPU": 4, "MemTotal": 4294967296}` for `docker info`, and does nothing
otherwise.

- One US city and one non-US city, each in its own file, since the two take
  different paths through the prepare step: `santa rosa` and `orange` of
  `integration/e2e-cities-XS.csv`.
- All the parts: `features`, `stress`, `connectivity` and `measure`.
- `bna configure reset` before each run, because the fake `docker` does not
  remove the volume.
- A working folder per side, since the inputs go to `./data`. Both sides share
  the user cache, so they read the same downloads.

## Deployment Considerations

- **Docker image.** If the wheel of `bna-frontend` is left out of the
  `Dockerfile`, pip looks for it on PyPI, where the name is not ours: the build
  fails or, worse, installs someone else's package. Only a person can build the
  image, since agents have no access to Docker.
- **Python users.** Code that imports `bna.cli.common`, or calls
  `bna.cli.run_with.run_`, must use the new modules. The changelog says it.
- **Installing one wheel** of a release by hand now also takes the one of
  `bna-frontend`.
- No environment variable, configuration or data migration.

## Dependencies

No new third-party package. Three pull requests must have merged: #1429, which
implements `specs/0009-hide-stack-traces`, #1438 and #1410.
