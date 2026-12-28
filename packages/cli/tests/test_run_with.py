"""Test the run-with sub-command."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from typing import (
    TYPE_CHECKING,
    Any,
)

import pytest
from typer.testing import CliRunner

from bna.cli import (
    common,
    root,
    run_with,
)

if TYPE_CHECKING:
    import pathlib

DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/postgres"


class ImportStoppedError(Exception):
    """Stop the analysis once it has called the ingestor."""


def run_until_import(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
    **kwargs: Any,
) -> tuple[str, str]:
    """Run ``run_`` up to the import, and return the FIPS codes it passed on.

    Returns
    -------
    tuple[str, str]
        The FIPS code given to ``prepare_``, then to ``ingestor.all_wrapper``.
    """
    codes: list[str] = []

    async def fake_prepare(**prepare_kwargs: Any) -> None:
        codes.append(prepare_kwargs["fips_code"])

    async def stop_after_import(**import_kwargs: Any) -> None:
        codes.append(import_kwargs["fips_code"])
        raise ImportStoppedError

    monkeypatch.setattr(run_with.prepare, "prepare_", fake_prepare)
    monkeypatch.setattr(
        run_with.analysis,
        "osmnx_query",
        lambda *_: (None, None, "city"),
    )
    monkeypatch.setattr(run_with.ingestor, "all_wrapper", stop_after_import)
    with pytest.raises(ImportStoppedError):
        asyncio.run(
            run_with.run_(database_url=DATABASE_URL, data_dir=tmp_path, **kwargs),
        )
    prepared, imported = codes
    return prepared, imported


def test_run_pads_the_fips_code_of_a_us_city(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a code read without its leading zero, as by bna-batch, is padded."""
    codes = run_until_import(
        monkeypatch,
        tmp_path,
        country="united states",
        city="flagstaff",
        region="arizona",
        fips_code="423620",
    )
    assert codes == ("0423620", "0423620")


def test_run_resets_the_fips_code_of_a_non_us_city(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a non-US city is analyzed with the default FIPS code."""
    codes = run_until_import(
        monkeypatch,
        tmp_path,
        country="australia",
        city="orange",
        region="australia",
        fips_code="0",
    )
    assert codes == (common.DEFAULT_CITY_FIPS_CODE, common.DEFAULT_CITY_FIPS_CODE)


def test_run_requires_the_fips_code_of_a_us_city(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a US city cannot be analyzed without its own FIPS code."""
    with pytest.raises(ValueError, match="are required for US cities"):
        run_until_import(
            monkeypatch,
            tmp_path,
            country="usa",
            city="santa rosa",
            region="new mexico",
            fips_code="0",
        )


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


@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_compose_reports_the_error_that_stopped_the_analysis(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    cleanup_fails: bool,
) -> None:
    """Ensure a failed cleanup does not replace the original error."""

    def fake_run(args: list[str], **_: Any) -> None:
        if args[:3] == ["docker", "compose", "up"] or cleanup_fails:
            raise subprocess.CalledProcessError(1, args)

    # Keep Rich from wrapping the messages.
    monkeypatch.setenv("COLUMNS", "300")
    monkeypatch.setattr(run_with.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sys,
        "argv",
        ["bna", "run-with", "compose", "australia", "orange", "australia", "0"],
    )
    with pytest.raises(SystemExit) as exit_info:
        root.main()
    assert exit_info.value.code == 1
    error = capsys.readouterr().err
    assert "CalledProcessError: Command ['docker', 'compose', 'up'" in error
    assert ("Docker cleanup also failed" in error) is cleanup_fails
    assert "Traceback" not in error


def test_compose_fails_when_only_the_cleanup_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure a cleanup that fails after a successful analysis is an error."""

    def fake_run(args: list[str], **_: Any) -> None:
        if args[:3] == ["docker", "compose", "rm"]:
            raise subprocess.CalledProcessError(1, args)

    async def fake_run_(**_: Any) -> None:
        return None

    monkeypatch.setattr(run_with.subprocess, "run", fake_run)
    monkeypatch.setattr(run_with.configure, "docker", lambda _: None)
    monkeypatch.setattr(run_with, "run_", fake_run_)
    with pytest.raises(subprocess.CalledProcessError, match="'rm'"):
        run_with.compose("australia", "orange", "australia", "0")
