"""Test the command line."""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import pathlib
import shutil
import subprocess
import sys
from importlib import metadata
from typing import TYPE_CHECKING

import click
import pytest
import typer
from typer.testing import CliRunner

from bna.bench import (
    cities,
    compare,
    database,
    main,
    pipeline,
    report,
    timing,
    trees,
)
from bna.cli import common

if TYPE_CHECKING:
    from collections.abc import Callable
    from unittest.mock import MagicMock

    from pytest_mock import MockerFixture
    from typer.testing import Result

runner = CliRunner()


@pytest.fixture(autouse=True)
def isolated_environment(
    tmp_path: pathlib.Path, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Keep the ``.env`` of this repository out of the tests.

    Every subcommand loads the one of the working directory's repository into
    the environment: work outside any repository, and restore the environment.
    """
    mocker.patch.dict(os.environ)
    monkeypatch.chdir(tmp_path)


def test_version_prints_the_distribution_version() -> None:
    """Ensure ``--version`` prints the version of ``bna-bench``."""
    result = runner.invoke(main.app, ["--version"])
    assert result.exit_code == 0
    expected = f"bna-bench version: {metadata.version('bna-bench')}"
    assert expected in result.output


def test_help_does_not_read_the_distribution_metadata(mocker: MockerFixture) -> None:
    """Ensure the version is only looked up when ``--version`` is given."""
    lookup = mocker.patch.object(
        metadata, "version", side_effect=metadata.PackageNotFoundError
    )
    result = runner.invoke(main.app, ["--help"])
    assert result.exit_code == 0
    lookup.assert_not_called()


def export(path: pathlib.Path, mileage: str = "0.12203984838758929") -> pathlib.Path:
    """Write a one-file export folder."""
    path.mkdir()
    (path / "mileage.csv").write_text(f"feature_type,total_mileage\nlane,{mileage}\n")
    return path


@pytest.mark.parametrize("missing", ["baseline", "candidate"])
def test_compare_missing_folder(tmp_path: pathlib.Path, missing: str) -> None:
    """Ensure a missing folder is named and exits with 2."""
    folders = {"baseline": tmp_path / "a", "candidate": tmp_path / "b"}
    export(folders["candidate" if missing == "baseline" else "baseline"])
    result = runner.invoke(
        main.app, ["compare", str(folders["baseline"]), str(folders["candidate"])]
    )
    assert result.exit_code == 2
    assert str(folders[missing]) in result.output


def test_compare_file_is_not_a_folder(tmp_path: pathlib.Path) -> None:
    """Ensure a file given as a folder is an error."""
    a = export(tmp_path / "a")
    result = runner.invoke(main.app, ["compare", str(a), str(a / "mileage.csv")])
    assert result.exit_code == 2
    assert "not a directory" in result.output


def test_compare_same_exits_0(tmp_path: pathlib.Path) -> None:
    """Ensure identical folders exit with 0 and say so."""
    a = export(tmp_path / "a")
    b = export(tmp_path / "b", "0.1220398483875893")
    result = runner.invoke(main.app, ["compare", str(a), str(b)])
    assert result.exit_code == 0
    assert report.NO_CHANGE in result.output


def test_compare_tolerance_changes_the_verdict(tmp_path: pathlib.Path) -> None:
    """Ensure ``--tolerance 0`` turns float noise into a difference."""
    a = export(tmp_path / "a")
    b = export(tmp_path / "b", "0.1220398483875893")
    result = runner.invoke(main.app, ["compare", str(a), str(b), "--tolerance", "0"])
    assert result.exit_code == 1
    assert "| `total_mileage` | 1 |" in result.output


def test_compare_negative_tolerance_is_refused(tmp_path: pathlib.Path) -> None:
    """Ensure a negative tolerance is a usage error."""
    a = export(tmp_path / "a")
    result = runner.invoke(main.app, ["compare", str(a), str(a), "--tolerance", "-1"])
    assert result.exit_code == 2


def test_compare_unparsable_file_exits_2(tmp_path: pathlib.Path) -> None:
    """Ensure a file that cannot be parsed exits with 2."""
    a = export(tmp_path / "a")
    b = export(tmp_path / "b")
    (b / "mileage.csv").write_text("feature_type,total_mileage\nlane\n")
    result = runner.invoke(main.app, ["compare", str(a), str(b)])
    assert result.exit_code == 2
    assert "ERROR" in result.output


def test_compare_format_rich_renders(tmp_path: pathlib.Path) -> None:
    """Ensure ``--format rich`` renders the report, with the same exit code."""
    a = export(tmp_path / "a")
    result = runner.invoke(main.app, ["compare", str(a), str(a), "--format", "rich"])
    assert result.exit_code == 0
    assert "bna-bench compare" in result.output
    assert "# bna-bench" not in result.output
    assert "| --- |" not in result.output


def test_compare_format_markdown_and_auto_in_a_pipe(tmp_path: pathlib.Path) -> None:
    """Ensure ``markdown``, and ``auto`` off a terminal, print the Markdown."""
    a = export(tmp_path / "a")
    outputs = [
        runner.invoke(main.app, ["compare", str(a), str(a), *flags]).output
        for flags in ([], ["--format", "markdown"], ["--format", "MARKDOWN"])
    ]
    assert outputs[0].startswith("# bna-bench compare")
    assert outputs[0] == outputs[1] == outputs[2]


def test_compare_unknown_format_is_refused(tmp_path: pathlib.Path) -> None:
    """Ensure an unknown format is a usage error."""
    a = export(tmp_path / "a")
    result = runner.invoke(main.app, ["compare", str(a), str(a), "--format", "html"])
    assert result.exit_code == 2


def test_compare_empty_folders_is_an_error(tmp_path: pathlib.Path) -> None:
    """Ensure two folders with nothing to compare do not read as SAME."""
    for side in ("a", "b"):
        (tmp_path / side).mkdir()
    (tmp_path / "a" / "notes.txt").write_text("x\n")
    result = runner.invoke(
        main.app, ["compare", str(tmp_path / "a"), str(tmp_path / "b")]
    )
    assert result.exit_code == 2
    assert "holds a CSV or GeoJSON file to compare" in result.output
    assert report.NO_CHANGE not in result.output


def test_compare_writes_json(tmp_path: pathlib.Path) -> None:
    """Ensure ``--json`` writes the report with its exit code."""
    a = export(tmp_path / "a")
    b = export(tmp_path / "b", "0.5")
    out = tmp_path / "report.json"
    result = runner.invoke(main.app, ["compare", str(a), str(b), "--json", str(out)])
    assert result.exit_code == 1
    document = json.loads(out.read_text())
    assert document["exit_code"] == 1
    assert document["result"]["files"][0]["changed_cells"] == {"total_mileage": 1}


def test_compare_json_cannot_be_written(tmp_path: pathlib.Path) -> None:
    """Ensure an unwritable JSON path is an error."""
    a = export(tmp_path / "a")
    out = tmp_path / "missing" / "report.json"
    result = runner.invoke(main.app, ["compare", str(a), str(a), "--json", str(out)])
    assert result.exit_code == 2
    assert "cannot be written" in result.output


def test_compare_unreadable_folder_exits_2(
    tmp_path: pathlib.Path, mocker: MockerFixture
) -> None:
    """Ensure a file system error is an error (2), not "differs" (1)."""
    a = export(tmp_path / "a")
    mocker.patch.object(
        compare,
        "compare_folders",
        side_effect=PermissionError(13, "Permission denied", str(a)),
    )
    result = runner.invoke(main.app, ["compare", str(a), str(a)])
    assert result.exit_code == 2
    assert f"cannot compare the folders: {a}: Permission denied" in result.output


@pytest.mark.parametrize("flags", [[], ["-vv"]])
def test_unexpected_exception_exits_2(
    tmp_path: pathlib.Path,
    mocker: MockerFixture,
    capsys: pytest.CaptureFixture[str],
    flags: list[str],
) -> None:
    """Ensure a crash shows its traceback and exits with 2, not 1 ("differs")."""
    a = export(tmp_path / "a")
    mocker.patch.object(compare, "compare_folders", side_effect=RuntimeError("boom"))
    mocker.patch.object(sys, "argv", ["bna-bench", *flags, "compare", str(a), str(a)])
    # Typer installs its own hook; restore the original after the test.
    mocker.patch.object(sys, "excepthook", sys.excepthook)
    mocker.patch.object(main, "load_env_file")
    with pytest.raises(SystemExit) as raised:
        main.main()
    assert raised.value.code == 2
    # Typer colours the traceback when GITHUB_ACTIONS, FORCE_COLOR or PY_COLORS
    # is set (as on CI), which splits the message with ANSI codes.
    assert "RuntimeError: boom" in click.unstyle(capsys.readouterr().err)


@pytest.mark.parametrize("flags", [[], ["-vv"]])
def test_env_file_crash_exits_2(
    tmp_path: pathlib.Path,
    mocker: MockerFixture,
    capsys: pytest.CaptureFixture[str],
    flags: list[str],
) -> None:
    """Ensure a crash while loading ``.env`` is reported like any other."""
    a = export(tmp_path / "a")
    mocker.patch.object(sys, "argv", ["bna-bench", *flags, "compare", str(a), str(a)])
    mocker.patch.object(sys, "excepthook", sys.excepthook)
    mocker.patch.object(main, "load_env_file", side_effect=RuntimeError("boom"))
    with pytest.raises(SystemExit) as raised:
        main.main()
    assert raised.value.code == 2
    err = click.unstyle(capsys.readouterr().err)
    assert "Traceback" in err
    assert "RuntimeError: boom" in err


def test_verbose_sets_the_level_of_the_logger(tmp_path: pathlib.Path) -> None:
    """Ensure ``-v`` is an option of the app and shows the INFO records."""
    a = export(tmp_path / "a")
    result = runner.invoke(main.app, ["-v", "compare", str(a), str(a)])
    assert result.exit_code == 0, result.output
    assert common.log_level == logging.INFO


def test_app_exposes_the_verbose_option() -> None:
    """Ensure the app exposes ``-v`` and ``--verbose``."""
    command = typer.main.get_command(main.app)
    names = {opt for param in command.params for opt in param.opts}
    assert {"-v", "--verbose"} <= names


def test_main_keeps_the_exit_code(
    tmp_path: pathlib.Path, mocker: MockerFixture
) -> None:
    """Ensure the console script exits with the command's own exit code."""
    a = export(tmp_path / "a")
    mocker.patch.object(sys, "argv", ["bna-bench", "compare", str(a), str(a)])
    mocker.patch.object(main, "load_env_file")
    with pytest.raises(SystemExit) as raised:
        main.main()
    assert raised.value.code == 0


# --- .env ------------------------------------------------------------------

ENV_URL = "postgresql://postgres:postgres@localhost:5432/postgres"


@pytest.fixture
def env_repo(
    tmp_path: pathlib.Path, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
) -> pathlib.Path:
    """
    Make a throwaway repository with a ``.env``, and work from a subfolder.

    The environment is restored after the test, and ``DATABASE_URL`` is unset.
    """
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / ".env").write_text(f"DATABASE_URL={ENV_URL}\nBNA_BENCH_TEST=42\n")
    mocker.patch.dict(os.environ)
    os.environ.pop("DATABASE_URL", None)
    os.environ.pop("BNA_BENCH_TEST", None)
    monkeypatch.chdir(repo / "sub")
    return repo


def test_load_env_file_from_a_subfolder(env_repo: pathlib.Path) -> None:
    """Ensure every variable of the repository's ``.env`` is loaded."""
    assert main.load_env_file() == env_repo.resolve() / ".env"
    assert os.environ["DATABASE_URL"] == ENV_URL
    assert os.environ["BNA_BENCH_TEST"] == "42"


def test_load_env_file_keeps_exported_variables(env_repo: pathlib.Path) -> None:
    """Ensure an exported variable wins over the ``.env`` file."""
    del env_repo
    os.environ["DATABASE_URL"] = "postgresql://elsewhere/db"
    main.load_env_file()
    assert os.environ["DATABASE_URL"] == "postgresql://elsewhere/db"
    assert os.environ["BNA_BENCH_TEST"] == "42"


def test_load_env_file_without_a_env_file(env_repo: pathlib.Path) -> None:
    """Ensure a repository without ``.env`` loads nothing."""
    (env_repo / ".env").unlink()
    assert main.load_env_file() is None
    assert "DATABASE_URL" not in os.environ


def test_load_env_file_undecodable_is_skipped_with_a_warning(
    env_repo: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ensure a ``.env`` that is not UTF-8 warns instead of failing."""
    (env_repo / ".env").write_bytes(b"DATABASE_URL=postgresql://p\xe9@localhost\n")
    assert main.load_env_file() is None
    assert "DATABASE_URL" not in os.environ
    assert ".env is not loaded" in capsys.readouterr().err


def test_load_env_file_unreadable_is_skipped_with_a_warning(
    env_repo: pathlib.Path,
    mocker: MockerFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Ensure a ``.env`` that cannot be read warns instead of failing."""
    env_file = env_repo.resolve() / ".env"
    mocker.patch(
        "dotenv.load_dotenv",
        side_effect=PermissionError(13, "Permission denied", str(env_file)),
    )
    assert main.load_env_file() is None
    err = capsys.readouterr().err
    assert f"{env_file} is not loaded: {env_file}: Permission denied" in err


def test_compare_runs_despite_an_undecodable_env_file(
    env_repo: pathlib.Path, tmp_path: pathlib.Path, mocker: MockerFixture
) -> None:
    """Ensure a broken ``.env`` does not stop a command that needs no database."""
    (env_repo / ".env").write_bytes(b"\xff\xfe\n")
    a = export(tmp_path / "a")
    mocker.patch.object(sys, "argv", ["bna-bench", "compare", str(a), str(a)])
    with pytest.raises(SystemExit) as raised:
        main.main()
    assert raised.value.code == 0


def test_load_env_file_outside_a_repository(
    env_repo: pathlib.Path, mocker: MockerFixture
) -> None:
    """Ensure nothing is loaded, and nothing fails, outside a repository."""
    del env_repo
    mocker.patch.object(trees, "repo_root", side_effect=trees.TreeError("no repo"))
    assert main.load_env_file() is None
    assert "DATABASE_URL" not in os.environ


@pytest.mark.parametrize("option", ["--help", "--version"])
def test_help_and_version_do_not_load_the_env_file(
    mocker: MockerFixture, option: str
) -> None:
    """Ensure the ``.env`` file is only loaded for a subcommand."""
    load = mocker.patch.object(main, "load_env_file")
    result = runner.invoke(main.app, [option])
    assert result.exit_code == 0, result.output
    load.assert_not_called()


def test_subcommand_loads_the_env_file(
    tmp_path: pathlib.Path, mocker: MockerFixture
) -> None:
    """Ensure a subcommand loads the ``.env`` file, once."""
    a = export(tmp_path / "a")
    load = mocker.patch.object(main, "load_env_file")
    result = runner.invoke(main.app, ["compare", str(a), str(a)])
    assert result.exit_code == 0, result.output
    load.assert_called_once_with()


@pytest.mark.parametrize(
    ("exported", "flag", "expected"),
    [
        (None, [], ENV_URL),
        ("postgresql://exported/db", [], "postgresql://exported/db"),
        (
            "postgresql://exported/db",
            ["--database-url", "postgresql://flag/db"],
            "postgresql://flag/db",
        ),
    ],
)
def test_run_reads_the_database_url_from_the_env_file(
    env_repo: pathlib.Path,
    mocker: MockerFixture,
    exported: str | None,
    flag: list[str],
    expected: str,
) -> None:
    """Ensure ``--database-url`` wins over the export, which wins over ``.env``."""
    del env_repo
    if exported is not None:
        os.environ["DATABASE_URL"] = exported
    preflight = mocker.patch(
        "bna.bench.runner.preflight", side_effect=database.DatabaseError("stop")
    )
    mocker.patch.object(
        sys, "argv", ["bna-bench", "run", "feature", "spain", "valencia", *flag]
    )
    with pytest.raises(SystemExit) as raised:
        main.main()
    assert raised.value.code == 2
    assert preflight.call_args.args[0].database_url == expected


# --- run -------------------------------------------------------------------


@dataclasses.dataclass
class Bench:
    """The mocked building blocks of ``run``, and what they were called with."""

    repo: pathlib.Path
    work_dir: pathlib.Path
    ensure_tree: MagicMock
    time_city: MagicMock
    configure: MagicMock
    prepared: list[str] = dataclasses.field(default_factory=list)
    fail_prepare: set[str] = dataclasses.field(default_factory=set)
    candidate_mileage: str = "1.0"
    options: list[pipeline.AnalysisOptions] = dataclasses.field(default_factory=list)
    data_dirs: list[pathlib.Path] = dataclasses.field(default_factory=list)

    def invoke(self, *args: str) -> Result:
        """Run ``bna-bench run`` with the work directory and database set."""
        return runner.invoke(
            main.app,
            [
                "run",
                *args,
                "--work-dir",
                str(self.work_dir),
                "--database-url",
                "postgresql://postgres:postgres@localhost:5432/postgres",
            ],
        )

    def run_dirs(self) -> list[pathlib.Path]:
        """Return the run folders created."""
        return sorted((self.work_dir / "runs").iterdir())


SETTINGS = (
    report.Setting(
        name="work_mem", written="32MB", in_effect="4MB", status="not applied"
    ),
)
TIMINGS = (
    report.OrderTiming(
        order="A-B",
        baseline=report.Timing(mean=10.0, stdev=0.1, runs=3),
        candidate=report.Timing(mean=11.0, stdev=0.1, runs=3),
        relative=0.1,
    ),
)


@pytest.fixture
def bench(tmp_path: pathlib.Path, mocker: MockerFixture) -> Bench:
    """Mock git, the database, the trees, the pipeline and the timers."""
    repo = tmp_path / "repo"
    repo.mkdir()
    state = Bench(
        repo=repo,
        work_dir=tmp_path / "cache",
        ensure_tree=mocker.patch.object(
            trees,
            "ensure_tree",
            side_effect=lambda commit, work_dir, *_: (
                work_dir / "trees" / commit.sha / ".venv" / "bin" / "bna"
            ),
        ),
        time_city=mocker.patch.object(timing, "time_city", return_value=TIMINGS),
        configure=mocker.patch.object(database, "configure"),
    )
    mocker.patch.object(trees, "repo_root", return_value=repo)
    mocker.patch.object(
        trees, "resolve", side_effect=lambda ref, _: trees.Commit(ref, f"{ref:0<40}")
    )
    mocker.patch.object(trees, "check_ancestor")
    mocker.patch.object(database, "check_reachable")
    mocker.patch.object(database, "settings_snapshot", return_value=SETTINGS)
    mocker.patch.object(shutil, "which", return_value="/usr/bin/found")

    def prepare(
        bna: pathlib.Path,  # noqa: ARG001
        city: cities.City,
        data_dir: pathlib.Path,
        options: pipeline.AnalysisOptions,
        log: pathlib.Path,  # noqa: ARG001
    ) -> int:
        state.data_dirs.append(data_dir)
        state.prepared.append(city.city)
        state.options.append(options)
        return 3 if city.city in state.fail_prepare else 0

    def analyse(
        bna: pathlib.Path,
        city: cities.City,  # noqa: ARG001
        data_dir: pathlib.Path,  # noqa: ARG001
        export_dir: pathlib.Path,
        options: pipeline.AnalysisOptions,  # noqa: ARG001
        log: pathlib.Path,  # noqa: ARG001
    ) -> int:
        export_dir.mkdir(parents=True)
        mileage = state.candidate_mileage if "feature" in str(bna) else "1.0"
        (export_dir / "mileage.csv").write_text(
            f"feature_type,total_mileage\nlane,{mileage}\n"
        )
        return 0

    mocker.patch.object(pipeline, "prepare", side_effect=prepare)
    mocker.patch.object(pipeline, "analyse", side_effect=analyse)
    return state


def write_cities(path: pathlib.Path, *names: str) -> pathlib.Path:
    """Write a cities file."""
    rows = "".join(f"united states,new mexico,{n},0\n" for n in names)
    path.write_text(f"country,region,city,fips_code\n{rows}")
    return path


@pytest.mark.parametrize(
    ("setup", "args", "message"),
    [
        (
            lambda m: m.patch.object(
                trees, "resolve", side_effect=trees.TreeError("'nope' does not resolve")
            ),
            ["nope", "spain", "valencia"],
            "'nope' does not resolve",
        ),
        (
            lambda m: m.patch.object(
                trees, "check_ancestor", side_effect=trees.TreeError("rebase it")
            ),
            ["feature", "spain", "valencia"],
            "rebase it",
        ),
        (None, ["feature"], "no city given"),
        (None, ["feature", "spain"], "needs both COUNTRY and CITY"),
        (None, ["feature", "spain", "valencia", "--cities", "x.csv"], "both a city"),
        (None, ["feature", "--cities", "missing.csv"], "missing.csv"),
        (
            lambda m: m.patch.object(
                database,
                "check_reachable",
                side_effect=database.DatabaseError("unreachable: just compose-up"),
            ),
            ["feature", "spain", "valencia"],
            "just compose-up",
        ),
        (
            lambda m: m.patch.object(shutil, "which", return_value=None),
            ["feature", "spain", "valencia"],
            "uv is not installed",
        ),
    ],
)
def test_run_preflight_errors_stop_before_any_tree(
    bench: Bench,
    mocker: MockerFixture,
    setup: Callable[[MockerFixture], object] | None,
    args: list[str],
    message: str,
) -> None:
    """Ensure each preflight error exits 2 before a tree (Property 9)."""
    if setup is not None:
        setup(mocker)
    result = bench.invoke(*args)
    assert result.exit_code == 2, result.output
    assert message in result.output
    bench.ensure_tree.assert_not_called()


def test_run_cities_hint_names_the_integration_files(bench: Bench) -> None:
    """Ensure the city error points at the integration corpus."""
    result = bench.invoke("feature")
    assert "integration/e2e-cities-XS.csv" in result.output


def test_run_work_dir_inside_the_repository(bench: Bench) -> None:
    """Ensure a work directory in the repository is refused before any tree."""
    result = runner.invoke(
        main.app,
        [
            "run",
            "feature",
            "spain",
            "valencia",
            "--work-dir",
            str(bench.repo / ".bench"),
            "--database-url",
            "postgresql://localhost/postgres",
        ],
    )
    assert result.exit_code == 2
    assert "linters and formatters" in result.output
    bench.ensure_tree.assert_not_called()


def test_run_same_results_exits_0_and_writes_the_reports(bench: Bench) -> None:
    """Ensure a run without changes reports refs, commits, cities and settings."""
    result = bench.invoke("feature", "united states", "santa rosa", "new mexico")
    assert result.exit_code == 0, result.output
    assert report.NO_CHANGE in result.output
    assert "`feature` at `feature0000" in result.output
    assert "`main` at `main0000" in result.output
    assert "## ✅ santa rosa, new mexico, united states: SAME" in result.output
    assert "| work_mem | 32MB | 4MB | ⚠️ not applied |" in result.output
    bench.time_city.assert_not_called()
    [run_dir] = bench.run_dirs()
    assert run_dir.name.endswith("-main000-feature")
    assert (run_dir / "report.md").read_text() == result.stdout
    document = json.loads((run_dir / "report.json").read_text())
    assert document["exit_code"] == 0
    assert document["candidate"] == {"ref": "feature", "sha": f"{'feature':0<40}"}


def test_run_file_system_error_exits_2(bench: Bench) -> None:
    """Ensure a file system error is an error (2), not "differs" (1)."""
    bench.ensure_tree.side_effect = PermissionError(
        13, "Permission denied", "/readonly/trees"
    )
    result = bench.invoke("feature", "spain", "valencia")
    assert result.exit_code == 2, result.output
    assert "/readonly/trees: Permission denied" in result.output


def test_run_differences_exit_1(bench: Bench) -> None:
    """Ensure a changed result exits 1."""
    bench.candidate_mileage = "2.0"
    result = bench.invoke("feature", "--baseline", "main", "spain", "valencia")
    assert result.exit_code == 1, result.output
    assert "| `total_mileage` | 1 |" in result.output


def test_run_format_rich_keeps_report_md_markdown(bench: Bench) -> None:
    """Ensure ``--format rich`` renders standard output only (Requirement 3.8)."""
    result = bench.invoke("feature", "spain", "valencia", "--format", "rich")
    assert result.exit_code == 0, result.output
    assert "| --- |" not in result.stdout
    [run_dir] = bench.run_dirs()
    markdown = (run_dir / "report.md").read_text()
    assert markdown.startswith("# bna-bench: ")
    assert "| --- |" in markdown


def test_runs_share_the_prepared_inputs(bench: Bench) -> None:
    """Ensure every run prepares into one inputs folder, named in the report."""
    for i in range(2):
        result = bench.invoke("feature", "spain", "valencia")
        assert result.exit_code == 0, result.output
        # Both runs start in the same second: keep the first folder aside.
        for run_dir in bench.run_dirs():
            if not run_dir.name.endswith("-first"):
                run_dir.rename(run_dir.with_name(f"{run_dir.name}-{i}-first"))
    inputs = bench.work_dir / "inputs" / "default"
    assert bench.data_dirs == [inputs, inputs]
    assert f"- **Inputs**: `{inputs}`" in result.output
    assert json.loads((bench.run_dirs()[-1] / "report.json").read_text())[
        "inputs_dir"
    ] == str(inputs)


def test_run_empty_exports_fail_the_city(bench: Bench, mocker: MockerFixture) -> None:
    """Ensure a city whose trees export nothing is a failure, not SAME."""

    def analyse_nothing(
        bna: pathlib.Path,  # noqa: ARG001
        city: cities.City,  # noqa: ARG001
        data_dir: pathlib.Path,  # noqa: ARG001
        export_dir: pathlib.Path,
        options: pipeline.AnalysisOptions,  # noqa: ARG001
        log: pathlib.Path,  # noqa: ARG001
    ) -> int:
        export_dir.mkdir(parents=True)
        return 0

    mocker.patch.object(pipeline, "analyse", side_effect=analyse_nothing)
    result = bench.invoke("feature", "spain", "valencia")
    assert result.exit_code == 2, result.output
    assert "neither tree exported a CSV or GeoJSON file" in result.output
    assert "valencia, spain, spain: FAILED" in result.output
    assert report.NO_CHANGE not in result.output


def test_run_relative_work_dir_is_made_absolute(
    bench: Bench, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ensure a relative work directory still reaches every tree and run."""
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        main.app,
        ["run", "feature", "spain", "valencia", "--work-dir", "relative"],
        env={"DATABASE_URL": "postgresql://postgres@localhost/postgres"},
    )
    assert result.exit_code == 0, result.output
    work_dirs = {call.args[1] for call in bench.ensure_tree.call_args_list}
    assert work_dirs == {tmp_path / "relative"}
    assert bench.data_dirs == [tmp_path / "relative" / "inputs" / "default"]


def test_preflight_makes_the_work_dir_absolute(
    bench: Bench, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ensure ``preflight`` resolves a relative work directory itself."""
    del bench
    monkeypatch.chdir(tmp_path)
    plan = main.runner.preflight(
        main.runner.Request(
            candidate="feature",
            country="spain",
            city="valencia",
            work_dir=pathlib.Path("relative"),
            database_url="postgresql://localhost/postgres",
        )
    )
    assert plan.work_dir == tmp_path / "relative"


def test_run_failing_city_lets_the_next_one_run(
    bench: Bench, tmp_path: pathlib.Path
) -> None:
    """Ensure a failure is recorded, the next city runs, and the exit is 2."""
    bench.fail_prepare = {"santa rosa"}
    csv_file = write_cities(tmp_path / "cities.csv", "santa rosa", "ruidoso")
    result = bench.invoke("feature", "--cities", str(csv_file))
    assert result.exit_code == 2, result.output
    assert bench.prepared == ["santa rosa", "ruidoso"]
    assert "santa rosa, new mexico, united states: FAILED" in result.output
    assert "prepare.log" in result.output
    assert "ruidoso, new mexico, united states: SAME" in result.output
    assert "**1 failed**, 1 `SAME`." in result.output


def test_run_timed(bench: Bench, mocker: MockerFixture) -> None:
    """Ensure --runs ≥ 2 times each city, and names the fallback timer."""
    mocker.patch.object(
        shutil, "which", side_effect=lambda name: None if name == "hyperfine" else name
    )
    result = bench.invoke("feature", "spain", "valencia", "--runs", "3")
    assert result.exit_code == 0, result.output
    bench.time_city.assert_called_once()
    assert bench.time_city.call_args.kwargs["runs"] == 3
    assert "built-in (time.perf_counter), compute stage" in result.output
    assert "hyperfine is not installed" in result.output


def test_run_options_reach_the_pipeline(bench: Bench) -> None:
    """Ensure the shared options and the database sizing are passed on."""
    result = bench.invoke(
        "feature",
        "spain",
        "valencia",
        "--lodes-year",
        "2019",
        "--with-parts",
        "features",
        "--db-cores",
        "8",
        "--db-memory",
        "16384",
    )
    assert result.exit_code == 0, result.output
    [options] = bench.options
    assert (options.lodes_year, options.with_parts) == (2019, ("features",))
    bench.configure.assert_called_once_with(
        "postgresql://postgres:postgres@localhost:5432/postgres", 8, 16384
    )


# --- clean -----------------------------------------------------------------


@pytest.fixture
def git_repo(tmp_path: pathlib.Path, mocker: MockerFixture) -> pathlib.Path:
    """Make a throwaway repository the one ``clean`` works on."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    mocker.patch.object(trees, "repo_root", return_value=repo)
    return repo


def test_clean_populated_work_dir(
    tmp_path: pathlib.Path, git_repo: pathlib.Path
) -> None:
    """Ensure clean removes the trees, runs and prepared inputs."""
    del git_repo
    work_dir = tmp_path / "cache"
    for folder in ("trees/abc/.venv", "runs/20261205-140309-a-b", "inputs/default"):
        (work_dir / folder).mkdir(parents=True)
    (work_dir / "trees" / "abc.ready").write_text("abc\n")
    result = runner.invoke(main.app, ["clean", "--work-dir", str(work_dir)])
    assert result.exit_code == 0, result.output
    assert not work_dir.exists()
    assert "Deleted 3 items (including hidden)" in result.stdout
    assert "Space reclaimed: 0.0 GB" in result.stdout
    assert "DRY RUN" not in result.stdout


def test_clean_dry_run_keeps_the_work_dir(
    tmp_path: pathlib.Path, git_repo: pathlib.Path
) -> None:
    """Ensure a dry run reports what clean would remove and removes nothing."""
    del git_repo
    work_dir = tmp_path / "cache"
    (work_dir / "runs").mkdir(parents=True)
    (work_dir / "runs" / "export.csv").write_bytes(b"x" * 1024**2)
    result = runner.invoke(
        main.app, ["clean", "--dry-run", "--work-dir", str(work_dir)]
    )
    assert result.exit_code == 0, result.output
    assert (work_dir / "runs" / "export.csv").exists()
    assert result.stdout.splitlines() == [
        "=== DRY RUN PREVIEW ===",
        "Deleted 1 items (including hidden)",
        "Space reclaimed: 0.001 GB",
    ]


def test_clean_dry_run_refuses_an_unrelated_folder(
    tmp_path: pathlib.Path, git_repo: pathlib.Path
) -> None:
    """Ensure a dry run refuses a folder that clean would refuse."""
    del git_repo
    (tmp_path / "documents").mkdir()
    (tmp_path / "documents" / "thesis.pdf").write_text("x")
    result = runner.invoke(
        main.app, ["clean", "-n", "--work-dir", str(tmp_path / "documents")]
    )
    assert result.exit_code == 2
    assert "does not look like a bna-bench work directory" in result.output


def test_clean_quiet_prints_no_report(
    tmp_path: pathlib.Path, git_repo: pathlib.Path
) -> None:
    """Ensure the quiet mode removes the work directory without a report."""
    del git_repo
    work_dir = tmp_path / "cache"
    (work_dir / "runs").mkdir(parents=True)
    result = runner.invoke(main.app, ["clean", "-q", "--work-dir", str(work_dir)])
    assert result.exit_code == 0, result.output
    assert not work_dir.exists()
    assert not result.stdout


def test_clean_empty_work_dir(tmp_path: pathlib.Path, git_repo: pathlib.Path) -> None:
    """Ensure cleaning a missing or empty work directory succeeds."""
    del git_repo
    result = runner.invoke(main.app, ["clean", "--work-dir", str(tmp_path / "none")])
    assert result.exit_code == 0, result.output
    assert "Deleted 0 items (including hidden)" in result.stdout
    (tmp_path / "empty").mkdir()
    result = runner.invoke(main.app, ["clean", "--work-dir", str(tmp_path / "empty")])
    assert result.exit_code == 0, result.output
    assert not (tmp_path / "empty").exists()


def test_clean_refuses_an_unrelated_folder(
    tmp_path: pathlib.Path, git_repo: pathlib.Path
) -> None:
    """Ensure a folder that is not a work directory is left untouched."""
    del git_repo
    (tmp_path / "documents").mkdir()
    (tmp_path / "documents" / "thesis.pdf").write_text("x")
    result = runner.invoke(
        main.app, ["clean", "--work-dir", str(tmp_path / "documents")]
    )
    assert result.exit_code == 2
    assert "does not look like a bna-bench work directory" in result.output
    assert (tmp_path / "documents" / "thesis.pdf").exists()


def test_run_failing_analysis_names_the_side(
    bench: Bench, mocker: MockerFixture
) -> None:
    """Ensure a failing candidate analysis names the side and its log."""
    mocker.patch.object(pipeline, "analyse", side_effect=[0, 5])
    result = bench.invoke("feature", "spain", "valencia")
    assert result.exit_code == 2, result.output
    assert "the candidate analysis failed (exit code 5)" in result.output
    assert "candidate.log" in result.output


def test_run_failing_timing_keeps_the_comparison(bench: Bench) -> None:
    """Ensure a failed timing is reported next to the comparison, exit 2."""
    bench.time_city.side_effect = timing.TimingError("hyperfine failed; see t.log")
    result = bench.invoke("feature", "spain", "valencia", "--runs", "2")
    assert result.exit_code == 2, result.output
    assert "valencia, spain, spain: SAME" in result.output
    assert "timing failed: hyperfine failed; see t.log" in result.output
