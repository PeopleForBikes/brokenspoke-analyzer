"""Test the main module."""

from __future__ import annotations

import sys
from importlib import metadata
from typing import TYPE_CHECKING

import pytest
import typer
from typer.testing import CliRunner

from bna.cache_warmer import main

if TYPE_CHECKING:
    from unittest.mock import (
        AsyncMock,
        MagicMock,
    )

    from pytest_mock import MockerFixture

runner = CliRunner()


@pytest.fixture
def run_downloads(mocker: MockerFixture) -> AsyncMock:
    """Replace the downloads."""
    return mocker.patch.object(main, "_run_downloads", new=mocker.AsyncMock())


@pytest.fixture
def build_store(mocker: MockerFixture) -> MagicMock:
    """Replace the store construction, which would touch the user cache."""
    return mocker.patch.object(main, "_build_store")


def test_help_lists_the_subcommands() -> None:
    """Ensure the help advertises every cache target."""
    result = runner.invoke(main.app, ["--help"])
    assert result.exit_code == 0
    for subcommand in ["local", "s3"]:
        assert subcommand in result.output


def test_app_exposes_the_global_options() -> None:
    """Ensure the app exposes ``--version``, ``-v`` and ``--verbose``."""
    command = typer.main.get_command(main.app)
    names = {opt for param in command.params for opt in param.opts}
    assert {"--version", "-v", "--verbose"} <= names


def test_version_prints_the_distribution_version() -> None:
    """Ensure ``--version`` prints the version of ``bna-cache-warmer``."""
    result = runner.invoke(main.app, ["--version"])
    assert result.exit_code == 0, result.output
    expected = f"bna-cache-warmer version: {metadata.version('bna-cache-warmer')}"
    assert expected in result.output


@pytest.mark.parametrize(
    ("flags", "clear_osm"),
    [([], False), (["--clear-osm"], True)],
)
def test_local_warms_the_user_cache(
    run_downloads: AsyncMock,
    build_store: MagicMock,
    flags: list[str],
    *,
    clear_osm: bool,
) -> None:
    """Ensure ``local`` downloads into the user cache store."""
    result = runner.invoke(main.app, ["local", "--mirror", "https://mirror", *flags])
    assert result.exit_code == 0, result.output
    build_store.assert_called_once_with("https://mirror")
    run_downloads.assert_awaited_once_with(
        build_store.return_value,
        cache_only=True,
        clear_osm=clear_osm,
    )


def test_s3_warms_the_bucket(
    mocker: MockerFixture,
    run_downloads: AsyncMock,
    build_store: MagicMock,
) -> None:
    """Ensure ``s3`` downloads into a store whose cache is the given bucket."""
    create_s3_store = mocker.patch.object(main.exporter, "create_s3_store")
    result = runner.invoke(main.app, ["s3", "--bucket", "warm-bucket"])
    assert result.exit_code == 0, result.output
    build_store.assert_called_once_with(None)
    create_s3_store.assert_called_once_with("warm-bucket")
    store = build_store.return_value
    assert store.cache is create_s3_store.return_value
    run_downloads.assert_awaited_once_with(store, cache_only=True, clear_osm=False)


def run_main(monkeypatch: pytest.MonkeyPatch, *args: str) -> int | str | None:
    """Run the console script with ``args`` and return its exit code."""
    monkeypatch.setattr(sys, "argv", ["bna-cache-warmer", *args])
    with pytest.raises(SystemExit) as exit_info:
        main.main()
    return exit_info.value.code


def test_console_script_runs_main() -> None:
    """Ensure ``bna-cache-warmer`` starts from ``main``, which formats the errors."""
    (script,) = metadata.entry_points(group="console_scripts", name="bna-cache-warmer")
    assert script.load() is main.main


@pytest.mark.usefixtures("build_store")
@pytest.mark.parametrize("flags", [[], ["-v"]])
def test_main_hides_the_stack_trace_below_debug(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    run_downloads: AsyncMock,
    flags: list[str],
) -> None:
    """Ensure an error is one record on stderr, without a trace, below DEBUG."""
    run_downloads.side_effect = RuntimeError("no network")
    assert run_main(monkeypatch, *flags, "local") == 1
    output = capsys.readouterr()
    assert "RuntimeError: no network" in output.err
    assert "Run again with -vv to see the stack trace." in output.err
    assert "Traceback" not in output.err
    assert output.out == ""


@pytest.mark.usefixtures("build_store")
@pytest.mark.parametrize("flags", [["-vv"], ["-vvv"]])
def test_main_raises_the_error_from_debug(
    monkeypatch: pytest.MonkeyPatch, run_downloads: AsyncMock, flags: list[str]
) -> None:
    """Ensure the error propagates, so Typer prints its stack trace."""
    run_downloads.side_effect = RuntimeError("no network")
    monkeypatch.setattr(sys, "argv", ["bna-cache-warmer", *flags, "local"])
    with pytest.raises(RuntimeError, match="no network"):
        main.main()


def test_main_without_arguments_prints_the_help(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    run_downloads: AsyncMock,
) -> None:
    """Ensure ``main`` alone does not warm the local cache."""
    run_main(monkeypatch)
    output = capsys.readouterr()
    assert "Usage:" in output.out + output.err
    run_downloads.assert_not_called()


def test_main_exits_2_on_an_unknown_subcommand(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ensure a usage error is reported by Typer, not as an unexpected error."""
    assert run_main(monkeypatch, "unknown") == 2
    assert "Run again with -vv" not in capsys.readouterr().err
