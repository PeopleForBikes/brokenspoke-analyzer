"""Test the run-with sub-command."""

from __future__ import annotations

from typing import (
    TYPE_CHECKING,
    Any,
)
from unittest.mock import MagicMock

import click
import pytest
from typer.testing import CliRunner

from bna.cli import (
    common,
    root,
    run_with,
)

if TYPE_CHECKING:
    import pathlib

runner = CliRunner()


@pytest.fixture
def run_calls(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Record the arguments ``compose`` passes to ``run_``, without Docker."""
    calls: list[dict[str, Any]] = []

    async def fake_run_(**kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(run_with, "run_", fake_run_)
    monkeypatch.setattr(run_with.configure, "docker", lambda _: None)
    monkeypatch.setattr(
        run_with.subprocess, "run", lambda *_, **__: MagicMock(returncode=0)
    )
    return calls


def invoke_compose(tmp_path: pathlib.Path, *args: str):
    """Invoke ``bna run-with compose`` with temporary data and export dirs."""
    return runner.invoke(
        root.app,
        [
            "run-with",
            "compose",
            *args,
            "--data-dir",
            str(tmp_path),
            "--export-dir",
            str(tmp_path),
        ],
    )


def test_compose_pads_the_fips_code_of_a_us_city(
    run_calls: list[dict[str, Any]],
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a code read without its leading zero, as by bna-batch, is padded."""
    result = invoke_compose(tmp_path, "usa", "flagstaff", "arizona", "423620")

    assert result.exit_code == 0, result.output
    (kwargs,) = run_calls
    assert kwargs["fips_code"] == "0423620"


def test_compose_resets_the_fips_code_of_a_non_us_city(
    run_calls: list[dict[str, Any]],
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a non-US city is analyzed with the default FIPS code."""
    result = invoke_compose(tmp_path, "australia", "orange", "australia", "0")

    assert result.exit_code == 0, result.output
    (kwargs,) = run_calls
    assert kwargs["fips_code"] == common.DEFAULT_CITY_FIPS_CODE


def test_compose_requires_the_fips_code_of_a_us_city(
    run_calls: list[dict[str, Any]],
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a US city cannot be analyzed without its own FIPS code."""
    result = invoke_compose(tmp_path, "usa", "santa rosa", "new mexico")

    assert result.exit_code == 2, result.output
    assert "a FIPS code is required for US cities" in " ".join(
        click.unstyle(result.output).replace("│", " ").split()
    )
    assert run_calls == []


@pytest.mark.parametrize(
    ("flags", "capture_output"),
    [([], True), (["-v"], False)],
)
def test_compose_shows_docker_output_when_verbose(
    monkeypatch: pytest.MonkeyPatch,
    flags: list[str],
    *,
    capture_output: bool,
) -> None:
    """Ensure ``-v`` lets ``docker compose up`` write to the terminal.

    The verbosity is set by the root callback, after the modules are imported,
    so ``run-with compose`` must read it when it runs.
    """
    calls: list[tuple[list[str], dict[str, Any]]] = []

    def fake_run(args: list[str], **kwargs: Any) -> None:
        calls.append((args, kwargs))

    async def fake_run_(**_: Any) -> None:
        return None

    monkeypatch.setattr(run_with.subprocess, "run", fake_run)
    monkeypatch.setattr(run_with.configure, "docker", lambda _: None)
    monkeypatch.setattr(run_with, "run_", fake_run_)
    result = CliRunner().invoke(
        root.app,
        [*flags, "run-with", "compose", "australia", "orange", "australia", "0"],
    )
    assert result.exit_code == 0, result.output
    up_args, up_kwargs = calls[0]
    assert up_args == ["docker", "compose", "up", "-d", "--wait"]
    assert up_kwargs["capture_output"] is capture_output
