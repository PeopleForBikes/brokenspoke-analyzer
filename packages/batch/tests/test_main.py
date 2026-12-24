"""Test the main module."""

from __future__ import annotations

import subprocess
import sys
from importlib import metadata
from typing import (
    TYPE_CHECKING,
    Any,
)

import pytest
import typer
from typer.testing import CliRunner

from bna.batch import main
from bna.lib import constant

if TYPE_CHECKING:
    import pathlib
    from unittest.mock import MagicMock

    from pytest_mock import MockerFixture

runner = CliRunner()

app = typer.Typer()
app.command()(main.main)

CITIES_CSV = """country,region,city,fips_code
"united states","new mexico","santa rosa",3570670
spain,,valencia,0
"""


@pytest.fixture
def compose(mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Replace the analysis run, and restore the environment ``main`` changes."""
    monkeypatch.setenv("BNA_EXPERIMENTAL", "")
    monkeypatch.setenv("BNA_CACHING_STRATEGY", "")
    return mocker.patch.object(main.run_with, "compose")


@pytest.fixture
def batch_file(tmp_path: pathlib.Path) -> pathlib.Path:
    """Write a batch file with a US city and a city without a region."""
    path = tmp_path / "cities.csv"
    path.write_text(CITIES_CSV)
    return path


def test_command_exposes_the_options() -> None:
    """Ensure the command exposes the batch file and every option."""
    command = typer.main.get_command(app)
    names = {opt for param in command.params for opt in param.opts}
    assert {
        "batch_file",
        "--export-dir",
        "--lodes-year",
        "--with-parts",
        "--worldpop-year",
        "--version",
        "-v",
        "--verbose",
    } <= names


def test_version_does_not_need_a_batch_file(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure ``--version`` works even when the batch file does not exist."""
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["missing.csv", "--version"])
    assert result.exit_code == 0, result.output
    assert f"bna-batch version: {metadata.version('bna-batch')}" in result.output


def test_runs_one_analysis_per_city(
    compose: MagicMock,
    batch_file: pathlib.Path,
) -> None:
    """Ensure every row runs an analysis, the region defaulting to the country."""
    result = runner.invoke(app, [str(batch_file)])
    assert result.exit_code == 0, result.output
    assert compose.call_count == 2
    first, second = (call.kwargs for call in compose.call_args_list)
    assert (first["country"], first["region"], first["city"], first["fips_code"]) == (
        "united states",
        "new mexico",
        "santa rosa",
        "3570670",
    )
    assert (second["country"], second["region"], second["city"]) == (
        "spain",
        "spain",
        "valencia",
    )
    for kwargs in (first, second):
        assert kwargs["with_parts"] == [constant.ComputePart.MEASURE]


def test_with_parts_is_passed_through(
    compose: MagicMock,
    batch_file: pathlib.Path,
) -> None:
    """Ensure ``--with-parts`` replaces the default parts."""
    result = runner.invoke(
        app,
        [str(batch_file), "--with-parts", "features", "--with-parts", "stress"],
    )
    assert result.exit_code == 0, result.output
    for call in compose.call_args_list:
        assert call.kwargs["with_parts"] == [
            constant.ComputePart.FEATURES,
            constant.ComputePart.STRESS,
        ]


def test_enables_experimental_features_and_the_user_cache(
    compose: MagicMock,  # noqa: ARG001
    batch_file: pathlib.Path,
) -> None:
    """Ensure a batch runs with experimental features and the user cache."""
    result = runner.invoke(app, [str(batch_file)])
    assert result.exit_code == 0, result.output
    assert main.os.environ["BNA_EXPERIMENTAL"] == "1"
    assert main.os.environ["BNA_CACHING_STRATEGY"] == "USER_CACHE"


def test_refuses_a_us_city_without_a_region(
    compose: MagicMock,
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a US city without a state is refused, not analyzed as non-US."""
    path = tmp_path / "cities.csv"
    path.write_text('country,region,city,fips_code\nusa,,"santa rosa",3570670\n')
    result = runner.invoke(app, [str(path)])
    assert isinstance(result.exception, ValueError), result.output
    assert str(result.exception) == (
        "`state` and `fips_code` are required for US cities"
    )
    compose.assert_not_called()


def test_pads_the_fips_code_of_a_us_city(
    compose: MagicMock,
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a FIPS code read without its leading zero is padded."""
    path = tmp_path / "cities.csv"
    path.write_text("country,region,city,fips_code\nusa,arizona,flagstaff,423620\n")
    result = runner.invoke(app, [str(path)])
    assert result.exit_code == 0, result.output
    assert compose.call_args.kwargs["fips_code"] == "0423620"


def run_app(monkeypatch: pytest.MonkeyPatch, *args: str) -> int | str | None:
    """Run the console script with ``args`` and return its exit code."""
    monkeypatch.setattr(sys, "argv", ["bna-batch", *args])
    with pytest.raises(SystemExit) as exit_info:
        main.app()
    return exit_info.value.code


@pytest.mark.parametrize("flags", [[], ["-v"]])
def test_app_hides_the_stack_trace_below_debug(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    compose: MagicMock,
    batch_file: pathlib.Path,
    flags: list[str],
) -> None:
    """Ensure an error is one record on stderr, without a trace, below DEBUG."""
    compose.side_effect = RuntimeError("no docker")
    assert run_app(monkeypatch, *flags, str(batch_file)) == 1
    output = capsys.readouterr()
    assert "RuntimeError: no docker" in output.err
    assert "Run again with -vv to see the stack trace." in output.err
    assert "Traceback" not in output.err
    assert output.out == ""


@pytest.mark.parametrize("flags", [["-vv"], ["-vvv"]])
def test_app_raises_the_error_from_debug(
    monkeypatch: pytest.MonkeyPatch,
    compose: MagicMock,
    batch_file: pathlib.Path,
    flags: list[str],
) -> None:
    """Ensure the error propagates, so Typer prints its stack trace."""
    compose.side_effect = RuntimeError("no docker")
    monkeypatch.setattr(sys, "argv", ["bna-batch", *flags, str(batch_file)])
    with pytest.raises(RuntimeError, match="no docker"):
        main.app()


def test_app_exits_2_on_an_unknown_option(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ensure a usage error is reported by Typer, not as an unexpected error."""
    assert run_app(monkeypatch, "--unknown") == 2
    assert "Run again with -vv" not in capsys.readouterr().err


@pytest.mark.parametrize(
    ("flags", "capture_output"),
    [([], True), (["-v"], False)],
)
def test_app_shows_docker_output_when_verbose(
    monkeypatch: pytest.MonkeyPatch,
    batch_file: pathlib.Path,
    flags: list[str],
    *,
    capture_output: bool,
) -> None:
    """Ensure ``-v`` lets ``docker compose up`` write to the terminal."""
    calls: list[tuple[list[str], dict[str, Any]]] = []

    def fake_run(args: list[str], **kwargs: Any) -> None:
        calls.append((args, kwargs))
        raise subprocess.CalledProcessError(1, args)

    # ``main`` changes both: restore them after the test.
    monkeypatch.setenv("BNA_EXPERIMENTAL", "")
    monkeypatch.setenv("BNA_CACHING_STRATEGY", "")
    monkeypatch.setattr(main.run_with.subprocess, "run", fake_run)
    assert run_app(monkeypatch, *flags, str(batch_file)) == 1
    up_args, up_kwargs = calls[0]
    assert up_args == ["docker", "compose", "up", "-d", "--wait"]
    assert up_kwargs["capture_output"] is capture_output
