"""Test the run-with sub-command."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from bna.cli import run_with
from bna.lib.database import dbcore

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/postgres"
RESTART = [
    ["docker", "compose", "restart", "postgres"],
    ["docker", "compose", "up", "-d", "--wait"],
]


@pytest.mark.parametrize(
    ("pending_restart", "commands"),
    [
        (["max_worker_processes", "shared_buffers"], RESTART),
        # The settings pending a restart are unknown: restart to be safe.
        (None, RESTART),
        ([], []),
    ],
)
def test_configure_compose_db_restarts_when_needed(
    mocker: MockerFixture,
    pending_restart: list[str] | None,
    commands: list[list[str]],
) -> None:
    """Ensure the database is restarted, not warned about, to apply its settings."""
    engine = mocker.patch.object(dbcore, "create_psycopg_engine").return_value
    configure = mocker.patch.object(
        dbcore,
        "configure_docker_db",
        return_value=pending_restart,
    )
    run = mocker.patch.object(run_with, "subprocess").run

    run_with.configure_compose_db(DATABASE_URL)

    configure.assert_called_once_with(engine, warn_restart=False)
    engine.dispose.assert_called_once()
    assert [call.args[0] for call in run.call_args_list] == commands
    for call in run.call_args_list:
        assert call.kwargs["check"] is True
