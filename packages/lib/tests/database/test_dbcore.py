"""Test the database helpers."""

from __future__ import annotations

from typing import (
    TYPE_CHECKING,
    Any,
    Self,
)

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


class FakeServer:
    """Answer the queries of ``reload_configuration`` like PostgreSQL does.

    The server reloads its configuration ``reload_delay`` queries after
    ``pg_reload_conf()``, as the reload is asynchronous; only then does it flag
    the settings pending a restart.
    """

    def __init__(self, pending_restart: list[str], reload_delay: int) -> None:
        self.pending_restart = pending_restart
        self.reload_delay = reload_delay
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
        if "pending_restart" in sql:
            return FakeResult(self.pending_restart if self.loaded_at else [])
        raise AssertionError(f"unexpected query: {sql}")


def test_reload_waits_for_the_reload(mocker: MockerFixture) -> None:
    """Ensure the settings pending a restart are read once the server reloaded."""
    mocker.patch.object(dbcore.time, "sleep")
    server = FakeServer(["max_worker_processes", "shared_buffers"], reload_delay=3)

    pending = dbcore.reload_configuration(server)  # ty: ignore[invalid-argument-type]

    assert pending == ["max_worker_processes", "shared_buffers"]
    assert sum("pg_reload_conf" in sql for sql in server.statements) == 1


def test_reload_gives_up_after_the_timeout(mocker: MockerFixture) -> None:
    """Ensure a server that never reloads does not block the command."""
    mocker.patch.object(dbcore.time, "sleep")
    mocker.patch.object(dbcore.time, "monotonic", side_effect=[0.0, 1.0, 6.0])
    warning = mocker.patch.object(dbcore.logger, "warning")
    server = FakeServer(["shared_buffers"], reload_delay=1_000)

    pending = dbcore.reload_configuration(server)  # ty: ignore[invalid-argument-type]

    assert pending == []
    warning.assert_called_once()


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

    dbcore.configure_system(engine, 4, 4096)

    execute.assert_called_once()
    reload_configuration.assert_called_once_with(engine)
    warning.assert_called_once()
    assert "max_worker_processes, shared_buffers" in warning.call_args.args[0]


def test_configure_system_without_restart(mocker: MockerFixture) -> None:
    """Ensure nothing is said when every setting is in effect."""
    mocker.patch.object(dbcore, "execute_with_autocommit")
    mocker.patch.object(dbcore, "reload_configuration", return_value=[])
    warning = mocker.patch.object(dbcore.logger, "warning")

    dbcore.configure_system(mocker.sentinel.engine, 4, 4096)

    warning.assert_not_called()
