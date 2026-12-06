"""Test reaching, configuring and inspecting the database (engine mocked)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
import sqlalchemy
from sqlalchemy.exc import (
    OperationalError,
    ProgrammingError,
)

from bna.bench import database
from bna.bench.database import SettingStatus
from bna.lib.database import dbcore

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

URL = "postgresql://postgres:secret@localhost:5432/postgres"

# Rows of `database.SETTINGS_QUERY` on PostgreSQL 18.1 after
# `bna configure custom 4 4096 postgres`, before `pg_reload_conf()`:
# (name, written, in_effect, unit, context, pending_restart, shown).
BEFORE_RELOAD = [
    ("checkpoint_completion_target", "0.9", "0.9", None, "sighup", False, "0.9"),
    ("effective_cache_size", "3072MB", "524288", "8kB", "user", False, "4GB"),
    ("effective_io_concurrency", "200", "16", None, "user", False, "16"),
    ("listen_addresses", "*", "*", None, "postmaster", False, "*"),
    ("maintenance_work_mem", "256MB", "65536", "kB", "user", False, "64MB"),
    ("max_connections", "100", "100", None, "postmaster", False, "100"),
    ("max_parallel_maintenance_workers", "2", "2", None, "user", False, "2"),
    ("max_parallel_workers", "4", "8", None, "user", False, "8"),
    ("max_parallel_workers_per_gather", "2", "2", None, "user", False, "2"),
    ("max_wal_size", "2048MB", "1024", "MB", "sighup", False, "1GB"),
    ("max_worker_processes", "4", "8", None, "postmaster", True, "8"),
    ("min_wal_size", "512MB", "80", "MB", "sighup", False, "80MB"),
    ("random_page_cost", "1.1", "4", None, "user", False, "4"),
    ("shared_buffers", "1024MB", "16384", "8kB", "postmaster", False, "128MB"),
    ("wal_buffers", "-1", "512", "8kB", "postmaster", False, "4MB"),
    ("work_mem", "32MB", "4096", "kB", "user", False, "4MB"),
]

# The same settings after `SELECT pg_reload_conf()` (issue #1331): every one is
# in effect except the `postmaster` ones, now flagged `pending_restart`.
AFTER_RELOAD = [
    ("effective_cache_size", "3072MB", "393216", "8kB", "user", False, "3GB"),
    ("maintenance_work_mem", "256MB", "262144", "kB", "user", False, "256MB"),
    ("max_wal_size", "2048MB", "2048", "MB", "sighup", False, "2GB"),
    ("min_wal_size", "512MB", "512", "MB", "sighup", False, "512MB"),
    ("random_page_cost", "1.1", "1.1", None, "user", False, "1.1"),
    ("shared_buffers", "1024MB", "16384", "8kB", "postmaster", True, "128MB"),
    ("max_worker_processes", "4", "8", None, "postmaster", True, "8"),
    ("wal_buffers", "-1", "512", "8kB", "postmaster", False, "4MB"),
    ("work_mem", "32MB", "32768", "kB", "user", False, "32MB"),
]

COLUMNS = (
    "name",
    "written",
    "in_effect",
    "unit",
    "context",
    "pending_restart",
    "shown",
)


def engine_returning(mocker: MockerFixture, rows: list[tuple]) -> MagicMock:
    """Make ``create_psycopg_engine`` return an engine whose queries give rows."""
    engine = MagicMock()
    engine.url = sqlalchemy.make_url(URL)
    conn = engine.connect.return_value.__enter__.return_value
    conn.execute.return_value.mappings.return_value.all.return_value = [
        dict(zip(COLUMNS, row, strict=True)) for row in rows
    ]
    mocker.patch.object(dbcore, "create_psycopg_engine", return_value=engine)
    return engine


def statuses(rows: list[tuple]) -> dict[str, SettingStatus]:
    """Compute the status of each captured row."""
    return {
        name: database.setting_status(
            written,
            in_effect,
            unit,
            restart_needed=context == "postmaster" or pending,
        )
        for name, written, in_effect, unit, context, pending, _ in rows
    }


def test_status_before_reload() -> None:
    """Ensure settings written but not reloaded are reported as such."""
    result = statuses(BEFORE_RELOAD)
    assert result["work_mem"] == SettingStatus.NOT_APPLIED
    assert result["max_wal_size"] == SettingStatus.NOT_APPLIED
    assert result["effective_io_concurrency"] == SettingStatus.NOT_APPLIED
    assert result["random_page_cost"] == SettingStatus.NOT_APPLIED
    assert result["shared_buffers"] == SettingStatus.WAITING_FOR_RESTART
    assert result["max_worker_processes"] == SettingStatus.WAITING_FOR_RESTART
    assert result["wal_buffers"] == SettingStatus.APPLIED
    assert result["checkpoint_completion_target"] == SettingStatus.APPLIED
    assert result["listen_addresses"] == SettingStatus.APPLIED
    assert result["max_parallel_workers_per_gather"] == SettingStatus.APPLIED


def test_status_after_reload() -> None:
    """Ensure a reload applies all but the postmaster settings."""
    result = statuses(AFTER_RELOAD)
    waiting = {n for n, s in result.items() if s == SettingStatus.WAITING_FOR_RESTART}
    assert waiting == {"shared_buffers", "max_worker_processes"}
    assert all(
        s == SettingStatus.APPLIED for n, s in result.items() if n not in waiting
    )


@pytest.mark.parametrize(
    ("written", "in_effect", "unit", "status"),
    [
        ("1GB", "131072", "8kB", SettingStatus.APPLIED),
        ("1min", "60", "s", SettingStatus.APPLIED),
        ("500ms", "1", "s", SettingStatus.NOT_APPLIED),
        ("on", "on", None, SettingStatus.APPLIED),
        ("on", "off", None, SettingStatus.NOT_APPLIED),
        ("TRUE", "on", None, SettingStatus.APPLIED),
        ("replica", "replica", None, SettingStatus.APPLIED),
        ("32MB", "32XB", "kB", SettingStatus.NOT_APPLIED),
    ],
)
def test_status_conversions(
    written: str, in_effect: str, unit: str | None, status: SettingStatus
) -> None:
    """Ensure units, booleans and text compare by value."""
    assert (
        database.setting_status(written, in_effect, unit, restart_needed=False)
        == status
    )


def test_snapshot_reads_every_written_setting(mocker: MockerFixture) -> None:
    """Ensure the snapshot shows the server's value and the status."""
    engine_returning(mocker, BEFORE_RELOAD)
    snapshot = database.settings_snapshot(URL)
    assert snapshot is not None
    assert [s.name for s in snapshot] == [row[0] for row in BEFORE_RELOAD]
    work_mem = next(s for s in snapshot if s.name == "work_mem")
    assert (work_mem.written, work_mem.in_effect, work_mem.status) == (
        "32MB",
        "4MB",
        "not applied",
    )


def test_snapshot_query_failure_gives_none(mocker: MockerFixture) -> None:
    """Ensure a failing query (no pg_read_all_settings) gives None."""
    engine = engine_returning(mocker, [])
    conn = engine.connect.return_value.__enter__.return_value
    conn.execute.side_effect = ProgrammingError(
        "SELECT", {}, Exception("permission denied for view pg_file_settings")
    )
    assert database.settings_snapshot(URL) is None
    engine.dispose.assert_called_once()


@pytest.mark.parametrize("url", [None, ""])
def test_unset_url(url: str | None) -> None:
    """Ensure an unset URL suggests starting a database."""
    with pytest.raises(database.DatabaseError, match=r"not set.*just compose-up"):
        database.check_reachable(url)


def test_unreachable_database(mocker: MockerFixture) -> None:
    """Ensure an unreachable database is named, password hidden, with a hint."""
    engine = engine_returning(mocker, [])
    engine.connect.side_effect = OperationalError(
        "SELECT 1", {}, Exception("connection refused\nIs the server running?")
    )
    with pytest.raises(database.DatabaseError) as raised:
        database.check_reachable(URL)
    message = str(raised.value)
    assert "postgres:***@localhost" in message
    assert "secret" not in message
    assert "connection refused" in message
    assert "just compose-up" in message


def test_unreachable_database_without_message(mocker: MockerFixture) -> None:
    """Ensure an error with an empty message is named by its type."""
    engine = engine_returning(mocker, [])
    engine.connect.side_effect = OperationalError("SELECT 1", {}, ConnectionError())
    with pytest.raises(database.DatabaseError, match=r"\(ConnectionError\)"):
        database.check_reachable(URL)


def test_reachable_database(mocker: MockerFixture) -> None:
    """Ensure a reachable database passes, and the engine is disposed of."""
    engine = engine_returning(mocker, [])
    database.check_reachable(URL)
    engine.dispose.assert_called_once()


def test_configure_uses_the_url_user(mocker: MockerFixture) -> None:
    """Ensure configure calls bna's configuration with the URL's user."""
    engine = engine_returning(mocker, [])
    configure_db = mocker.patch.object(dbcore, "configure_db")
    database.configure(URL, 8, 16384)
    configure_db.assert_called_once_with(engine, 8, 16384, "postgres")


def test_configure_without_user(mocker: MockerFixture) -> None:
    """Ensure a URL without a user is refused."""
    engine = engine_returning(mocker, [])
    engine.url = sqlalchemy.make_url("postgresql://localhost/postgres")
    configure_db = mocker.patch.object(dbcore, "configure_db")
    with pytest.raises(database.DatabaseError, match="no user"):
        database.configure("postgresql://localhost/postgres", 4, 4096)
    configure_db.assert_not_called()


def test_configure_failure(mocker: MockerFixture) -> None:
    """Ensure a failing ALTER SYSTEM is a DatabaseError."""
    engine_returning(mocker, [])
    mocker.patch.object(
        dbcore,
        "configure_db",
        side_effect=ProgrammingError(
            "ALTER SYSTEM", {}, Exception("must be superuser")
        ),
    )
    with pytest.raises(database.DatabaseError, match="must be superuser"):
        database.configure(URL, 4, 4096)
