"""Test the root module."""

import sys
from importlib import metadata
from typing import (
    Any,
    Self,
)

import pytest
import typer
from sqlalchemy import exc
from typer.testing import CliRunner

from bna.cli import root
from bna.lib.database import dbcore

runner = CliRunner()


class FailingConnection:
    """Reject every query the way PostgreSQL rejects a script."""

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def execute(self, statement: Any) -> None:
        raise exc.ProgrammingError(
            statement.text,
            None,
            RuntimeError("missing"),
        )


class FailingEngine:
    """Fail every transaction with a database error."""

    def begin(self) -> FailingConnection:
        return FailingConnection()


def test_help_lists_the_subcommands() -> None:
    """Ensure the top level help advertises every pipeline stage."""
    result = runner.invoke(root.app, ["--help"])
    assert result.exit_code == 0
    for subcommand in [
        "cache",
        "compute",
        "configure",
        "export",
        "import",
        "prepare",
        "run",
        "run-with",
    ]:
        assert subcommand in result.output


def test_version_reports_the_cli_distribution_version() -> None:
    """Ensure ``--version`` reads the version of the ``bna-cli`` distribution."""
    result = runner.invoke(root.app, ["--version"])
    assert result.exit_code == 0
    assert metadata.version("bna-cli") in result.output


def test_subcommand_help_runs_the_root_callback() -> None:
    """Ensure a subcommand runs the root callbacks, ``--version`` included.

    The root ``--help`` exits before the option callbacks run, so it cannot
    detect a callback that fails on every invocation.
    """
    result = runner.invoke(root.app, ["cache", "--help"])
    assert result.exit_code == 0, result.output


def failing_app(error: BaseException) -> typer.Typer:
    """Build an app with the root options and a ``fail`` command raising ``error``."""
    app = typer.Typer()
    app.callback()(root.callback)

    @app.command()
    def fail() -> None:
        raise error

    @app.command()
    def succeed() -> None:
        return

    return app


def run_main(
    monkeypatch: pytest.MonkeyPatch, app: typer.Typer, *args: str
) -> int | str | None:
    """Run ``root.main`` on ``app`` with ``args`` and return its exit code."""
    monkeypatch.setattr(root, "app", app)
    monkeypatch.setattr(sys, "argv", ["bna", *args])
    with pytest.raises(SystemExit) as exit_info:
        root.main()
    return exit_info.value.code


@pytest.mark.parametrize("flags", [[], ["-v"]])
def test_main_hides_the_stack_trace_below_debug(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, flags: list[str]
) -> None:
    """Ensure an error is one record on stderr, without a trace, below DEBUG."""
    app = failing_app(RuntimeError("database is gone"))
    assert run_main(monkeypatch, app, *flags, "fail") == 1
    output = capsys.readouterr()
    assert "RuntimeError: database is gone" in output.err
    assert "Run again with -vv to see the stack trace." in output.err
    assert "Traceback" not in output.err
    assert "raise error" not in output.err
    assert output.out == ""


@pytest.mark.parametrize("flags", [[], ["-v"]])
def test_main_shows_the_database_cause_without_the_sql(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
    flags: list[str],
) -> None:
    """Ensure a rejected script shows its cause without the script itself."""
    script = "\n".join(f"SELECT {line};" for line in range(4000))
    script += "\nSELECT LEAK_MARKER_9f3a;"
    with pytest.raises(exc.ProgrammingError) as excinfo:
        dbcore.execute_query(FailingEngine(), script)  # ty: ignore[invalid-argument-type]

    error = excinfo.value
    assert error.statement is None
    assert "missing" in str(error)
    assert "LEAK_MARKER_9f3a" not in str(error)
    app = failing_app(error)

    assert run_main(monkeypatch, app, *flags, "fail") == 1
    output = capsys.readouterr()
    assert "missing" in output.err
    assert "LEAK_MARKER_9f3a" not in output.err
    assert "Run again with -vv to see the stack trace." in output.err
    assert "Traceback" not in output.err
    assert output.out == ""


@pytest.mark.parametrize("flags", [["-vv"], ["-vvv"]])
def test_main_raises_the_error_from_debug(
    monkeypatch: pytest.MonkeyPatch, flags: list[str]
) -> None:
    """Ensure the error propagates, so Typer prints its stack trace."""
    monkeypatch.setattr(root, "app", failing_app(RuntimeError("database is gone")))
    monkeypatch.setattr(sys, "argv", ["bna", *flags, "fail"])
    with pytest.raises(RuntimeError, match="database is gone"):
        root.main()


def test_main_prints_markup_in_the_error_literally(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """Ensure Rich does not interpret brackets in the error message as markup."""
    app = failing_app(FileNotFoundError("[/x] [b]y[/b]"))
    assert run_main(monkeypatch, app, "fail") == 1
    output = capsys.readouterr()
    assert "[/x] [b]y[/b]" in output.err
    assert "Traceback" not in output.err


def test_main_names_an_error_without_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """Ensure an error without a message is still named."""
    assert run_main(monkeypatch, failing_app(KeyError()), "fail") == 1
    output = capsys.readouterr()
    assert "KeyError" in output.err


@pytest.mark.parametrize(
    ("args", "code"),
    [
        (["succeed"], 0),
        (["unknown-command"], 2),
        (["--version"], 0),
    ],
)
def test_main_keeps_the_exit_codes_of_normal_exits(
    monkeypatch: pytest.MonkeyPatch, args: list[str], code: int
) -> None:
    """Ensure success, usage errors and ``--version`` keep their exit codes."""
    assert run_main(monkeypatch, failing_app(RuntimeError()), *args) == code


def test_main_keeps_the_code_of_typer_exit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """Ensure ``typer.Exit`` is not reported as an error."""
    assert run_main(monkeypatch, failing_app(typer.Exit(3)), "fail") == 3
    output = capsys.readouterr()
    assert "Run again with -vv" not in output.out + output.err


def test_subcommand_does_not_read_the_distribution_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure a subcommand never looks up the distribution version.

    Typer runs the ``--version`` callback on every command, with ``value=None``
    when the flag is absent. It must only read the distribution metadata when
    the flag is given.
    """

    def fail(distribution: str) -> str:
        raise AssertionError(f"unexpected metadata lookup for {distribution}")

    monkeypatch.setattr(metadata, "version", fail)
    result = runner.invoke(root.app, ["cache", "dir"])
    assert result.exit_code == 0, result.output
