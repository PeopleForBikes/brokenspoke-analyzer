"""Test the database helpers."""

from __future__ import annotations

from typing import (
    TYPE_CHECKING,
    Any,
    Self,
)

import psycopg
import pytest
from sqlalchemy import exc

from bna.lib.database import dbcore

if TYPE_CHECKING:
    from pytest_mock import MockerFixture
    from sqlalchemy import TextClause


class FakeResult:
    """Return the rows of a query."""

    def __init__(self, rows: list[Any]) -> None:
        self.rows = rows

    def scalar_one(self) -> Any:
        """Return the only value."""
        (value,) = self.rows
        return value

    def scalars(self) -> list[Any]:
        """Return the values."""
        return self.rows

    def all(self) -> list[Any]:
        """Return the rows."""
        return self.rows


def denied(sql: str) -> exc.ProgrammingError:
    """Build the error SQLAlchemy raises when PostgreSQL denies a query."""
    return exc.ProgrammingError(
        sql,
        None,
        psycopg.errors.InsufficientPrivilege("permission denied"),
    )


class FakeServer:
    """Answer the queries of ``reload_configuration`` like PostgreSQL does.

    The server reloads its configuration ``reload_delay`` queries after
    ``pg_reload_conf()``, as the reload is asynchronous; only then does it flag
    the settings pending a restart.
    """

    def __init__(
        self,
        pending_restart: list[str],
        reload_delay: int,
        *,
        file_errors: list[tuple[str, int, str]] | None = None,
        denied: tuple[str, ...] = (),
    ) -> None:
        self.pending_restart = pending_restart
        self.reload_delay = reload_delay
        self.file_errors = file_errors or []
        self.denied = denied
        self.loaded_at = 0
        self.reloads_in: int | None = None
        self.statements: list[str] = []

    def execution_options(self, **_: Any) -> Self:
        """Ignore the isolation level."""
        return self

    def connect(self) -> Self:
        """Act as the connection too."""
        return self

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def execute(self, statement: TextClause) -> FakeResult:
        """Answer a query."""
        sql = statement.text
        self.statements.append(sql)
        if any(name in sql for name in self.denied):
            raise denied(sql)
        if self.reloads_in is not None:
            if self.reloads_in == 0:
                self.loaded_at += 1
                self.reloads_in = None
            else:
                self.reloads_in -= 1
        if "pg_reload_conf" in sql:
            self.reloads_in = self.reload_delay
            return FakeResult([True])
        if "pg_conf_load_time" in sql:
            return FakeResult([self.loaded_at])
        if "pg_file_settings" in sql:
            return FakeResult(self.file_errors)
        if "pending_restart" in sql:
            return FakeResult(self.pending_restart if self.loaded_at else [])
        raise AssertionError(f"unexpected query: {sql}")


def test_reload_waits_for_the_reload(mocker: MockerFixture) -> None:
    """Ensure the settings pending a restart are read once the server reloaded."""
    clock = mocker.patch.object(dbcore, "time")
    clock.monotonic.return_value = 0.0
    server = FakeServer(["max_worker_processes", "shared_buffers"], reload_delay=3)

    pending = dbcore.reload_configuration(server)  # ty: ignore[invalid-argument-type]

    assert pending == ["max_worker_processes", "shared_buffers"]
    assert sum("pg_reload_conf" in sql for sql in server.statements) == 1


@pytest.mark.parametrize(
    ("file_errors", "expected"),
    [
        ([], None),
        (
            [("/etc/postgresql.conf", 12, "syntax error")],
            "/etc/postgresql.conf:12: syntax error",
        ),
    ],
)
def test_reload_gives_up_after_the_timeout(
    mocker: MockerFixture,
    file_errors: list[tuple[str, int, str]],
    expected: str | None,
) -> None:
    """Ensure a server that never reloads does not block the command.

    Nothing is listed, since the server did not flag the settings pending a
    restart, and the errors of the configuration files are reported.
    """
    clock = mocker.patch.object(dbcore, "time")
    clock.monotonic.side_effect = [0.0, 1.0, 6.0]
    warning = mocker.patch.object(dbcore.logger, "warning")
    server = FakeServer(["shared_buffers"], reload_delay=1_000, file_errors=file_errors)

    pending = dbcore.reload_configuration(server)  # ty: ignore[invalid-argument-type]

    assert pending is None
    warning.assert_called_once()
    message = warning.call_args.args[0]
    assert "did not reload" in message
    if expected is None:
        assert "errors" not in message
    else:
        assert expected in message


def test_reload_without_the_file_settings_permission(mocker: MockerFixture) -> None:
    """Ensure a role that cannot read ``pg_file_settings`` still gets the warning."""
    clock = mocker.patch.object(dbcore, "time")
    clock.monotonic.side_effect = [0.0, 6.0]
    warning = mocker.patch.object(dbcore.logger, "warning")
    server = FakeServer([], reload_delay=1_000, denied=("pg_file_settings",))

    assert dbcore.reload_configuration(server) is None  # ty: ignore[invalid-argument-type]
    warning.assert_called_once()


def test_reload_without_the_reload_permission(mocker: MockerFixture) -> None:
    """Ensure a role allowed ``ALTER SYSTEM`` only is warned, not stopped."""
    warning = mocker.patch.object(dbcore.logger, "warning")
    server = FakeServer(["shared_buffers"], reload_delay=0, denied=("pg_reload_conf",))

    pending = dbcore.reload_configuration(server)  # ty: ignore[invalid-argument-type]

    assert pending is None
    warning.assert_called_once()
    assert "cannot reload" in warning.call_args.args[0]


def test_reload_raises_other_errors(mocker: MockerFixture) -> None:
    """Ensure only the permission errors are turned into a warning."""
    server = FakeServer([], reload_delay=0)
    error = exc.OperationalError("SELECT pg_reload_conf();", None, Exception("gone"))
    mocker.patch.object(server, "execute", side_effect=[FakeResult([0]), error])

    with pytest.raises(exc.OperationalError):
        dbcore.reload_configuration(server)  # ty: ignore[invalid-argument-type]


def test_configure_system_reloads_and_warns(mocker: MockerFixture) -> None:
    """Ensure the settings are reloaded and the ones pending a restart named."""
    execute = mocker.patch.object(dbcore, "execute_with_autocommit")
    reload_configuration = mocker.patch.object(
        dbcore,
        "reload_configuration",
        return_value=["max_worker_processes", "shared_buffers"],
    )
    warning = mocker.patch.object(dbcore.logger, "warning")
    engine = mocker.sentinel.engine

    pending = dbcore.configure_system(engine, 4, 4096)

    assert pending == ["max_worker_processes", "shared_buffers"]
    execute.assert_called_once()
    reload_configuration.assert_called_once_with(engine)
    warning.assert_called_once()
    message = warning.call_args.args[0]
    assert "max_worker_processes, shared_buffers" in message
    assert "docker compose" not in message


def test_configure_system_without_restart(mocker: MockerFixture) -> None:
    """Ensure nothing is said when every setting is in effect."""
    mocker.patch.object(dbcore, "execute_with_autocommit")
    mocker.patch.object(dbcore, "reload_configuration", return_value=[])
    warning = mocker.patch.object(dbcore.logger, "warning")

    dbcore.configure_system(mocker.sentinel.engine, 4, 4096)

    warning.assert_not_called()


def test_configure_system_without_reload(mocker: MockerFixture) -> None:
    """Ensure a restart is advised when the settings pending one are unknown."""
    mocker.patch.object(dbcore, "execute_with_autocommit")
    mocker.patch.object(dbcore, "reload_configuration", return_value=None)
    warning = mocker.patch.object(dbcore.logger, "warning")

    assert dbcore.configure_system(mocker.sentinel.engine, 4, 4096) is None
    warning.assert_called_once()
    assert "Restart" in warning.call_args.args[0]


@pytest.mark.parametrize("pending", [None, ["shared_buffers"]])
def test_configure_system_quiet(
    mocker: MockerFixture,
    pending: list[str] | None,
) -> None:
    """Ensure a caller that restarts the database itself is not warned."""
    mocker.patch.object(dbcore, "execute_with_autocommit")
    mocker.patch.object(dbcore, "reload_configuration", return_value=pending)
    warning = mocker.patch.object(dbcore.logger, "warning")

    result = dbcore.configure_system(
        mocker.sentinel.engine,
        4,
        4096,
        warn_restart=False,
    )

    assert result == pending
    warning.assert_not_called()


def test_configure_docker_db_passes_the_restart_through(
    mocker: MockerFixture,
) -> None:
    """Ensure the Docker configuration returns what ``configure_system`` does."""
    mocker.patch.object(
        dbcore.runner,
        "run_docker_info",
        return_value={"NCPU": 4, "MemTotal": 4096 * 1024**2},
    )
    configure_system = mocker.patch.object(
        dbcore,
        "configure_system",
        return_value=["shared_buffers"],
    )
    mocker.patch.object(dbcore, "configure_extensions")
    mocker.patch.object(dbcore, "configure_schemas")
    engine = mocker.MagicMock()
    engine.engine.url.username = "postgres"

    pending = dbcore.configure_docker_db(engine, warn_restart=False)

    assert pending == ["shared_buffers"]
    configure_system.assert_called_once_with(engine, 4, 4096, warn_restart=False)
