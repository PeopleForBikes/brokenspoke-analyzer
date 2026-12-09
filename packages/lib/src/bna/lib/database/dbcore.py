"""Define functions used to manipulate database data."""

import time
import typing
lazy import pathlib

from sqlalchemy import (
    create_engine,
    exc,
    text,
)
lazy from loguru import logger
lazy from sqlalchemy.engine import (
    Connection,
    Engine,
)

from bna.lib.core import (
    runner,
)

# The SQLSTATE of PostgreSQL's "permission denied" errors.
INSUFFICIENT_PRIVILEGE = "42501"


def execute_query(engine: Engine, query: str) -> None:
    """Execute a query and commit it."""
    with engine.begin() as conn:
        conn.execute(text(query))


def execute_sql_file(
    engine: Engine,
    sqlfile: pathlib.Path,
    bind_params: typing.Mapping[str, typing.Any] | None = None,
) -> None:
    """Execute a SQL file with substitutions, if provided."""
    logger.debug(f"Execute {sqlfile}")
    logger.debug(f"{bind_params=}")
    statements = sqlfile.read_text()
    if bind_params is not None:
        binding_names = sorted(bind_params.keys(), key=len, reverse=True)
        for binding_name in binding_names:
            param = bind_params[binding_name]
            substitute = param if param is not None else "NULL"
            statements = statements.replace(f":{binding_name}", f"{substitute}")
    execute_query(engine, statements)


def import_csv_file_with_header(
    engine: Engine,
    csvfile: pathlib.Path,
    table: str,
) -> None:
    """
    Import a CSV file into a table.

    refs:
    - https://www.psycopg.org/psycopg3/docs/basic/copy.html#copy
    - https://www.psycopg.org/articles/2020/11/15/psycopg3-copy/

    For some unknown and annoying reason, importing CSV data with a cursor does
    not work. Therefore we used `psql` as fallback.
    """
    database_url = engine.engine.url.set(drivername="postgresql").render_as_string(
        hide_password=False,
    )
    psql_cmd = (
        f"\\copy {table} FROM '{csvfile.resolve(strict=True)}' "
        "DELIMITER ',' CSV HEADER;"
    )
    runner.run_psql_command_string(database_url, psql_cmd)


def load_csv_file(
    engine: Engine,
    sqlfile: pathlib.Path,
    csvfile: pathlib.Path,
    table: str,
) -> None:
    """Create a table and load the data from the CSV file."""
    # Run the script to create the table.
    execute_sql_file(engine, sqlfile)

    # Load the data from the CSV file.
    import_csv_file_with_header(engine, csvfile, table)


def export_to_csv(engine: Engine, csvfile: pathlib.Path, query: str) -> None:
    """Dump the result of a `SELECT` query into a CSV file."""
    csvfile_str = sanitize_sql_filename(str(csvfile.resolve()))
    psql_cmd = f"\\copy ({query}) TO '{csvfile_str}' WITH (FORMAT CSV, HEADER);"
    database_url = engine.engine.url.set(drivername="postgresql").render_as_string(
        hide_password=False,
    )
    runner.run_psql_command_string(database_url, psql_cmd)


def configure_db(
    engine: Engine,
    cores: int,
    memory_mb: int,
    pguser: str,
    *,
    warn_restart: bool = True,
) -> list[str] | None:
    """
    Configure the database.

    Configures the database with the appropriate settings, extensions and schemas.

    This function is idempotent.

    Returns
    -------
    list[str] | None
        The settings pending a restart, as ``configure_system`` returns them.
    """
    pending_restart = configure_system(
        engine,
        cores,
        memory_mb,
        warn_restart=warn_restart,
    )
    configure_extensions(engine)
    configure_schemas(engine, pguser)
    return pending_restart


def configure_docker_db(
    engine: Engine,
    *,
    warn_restart: bool = True,
) -> list[str] | None:
    """
    Configure a database running in Docker.

    Returns
    -------
    list[str] | None
        The settings pending a restart, as ``configure_system`` returns them.
    """
    database_url = engine.engine.url
    pguser = database_url.username
    if not pguser:
        raise ValueError("postgresql user must be specified in the databsse engine URL")
    docker_info = runner.run_docker_info()
    docker_cores = docker_info["NCPU"]
    docker_memory_mb = docker_info["MemTotal"] // (1024**2)
    return configure_db(
        engine,
        docker_cores,
        docker_memory_mb,
        pguser,
        warn_restart=warn_restart,
    )


def create_psycopg_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine with the psycopg3 driver."""
    return create_engine(database_url.replace("postgresql://", "postgresql+psycopg://"))


def execute_with_autocommit(engine: Engine, statements: typing.Sequence[str]) -> None:
    """Execute a series of statements with autocommit."""
    with engine.execution_options(isolation_level="AUTOCOMMIT").connect() as conn:
        for statement in statements:
            conn.execute(text(statement))


def configure_system(
    engine: Engine,
    cores: int,
    memory_mb: int,
    *,
    warn_restart: bool = True,
) -> list[str] | None:
    """
    Configure the system parameters.

    The settings are written with ``ALTER SYSTEM``, then the configuration is
    reloaded so that they take effect. A warning names the settings that only
    take effect once the database is restarted.

    This requires elevated permissions: a role allowed to run ``ALTER SYSTEM``
    but not ``pg_reload_conf()`` writes the settings without applying them.

    Parameters
    ----------
    engine : Engine
        The engine of the database to configure.
    cores : int
        The number of cores to configure for.
    memory_mb : int
        The memory to configure for, in MB.
    warn_restart : bool
        Whether to warn about the settings that need a restart, for the
        callers that do not restart the database themselves.

    Returns
    -------
    list[str] | None
        The names of the settings that only take effect once the database is
        restarted, or ``None`` when the configuration was not reloaded, so that
        they are unknown.
    """
    statements = [
        f"ALTER SYSTEM SET shared_buffers TO '{memory_mb // 4}MB';",
        f"ALTER SYSTEM SET effective_cache_size TO '{3 * memory_mb // 4}MB';",
        f"ALTER SYSTEM SET work_mem TO '{8 * memory_mb // 1024}MB';",
        f"ALTER SYSTEM SET maintenance_work_mem TO '{memory_mb // 16}MB';",
        f"ALTER SYSTEM SET min_wal_size TO '{memory_mb // 8}MB';",
        f"ALTER SYSTEM SET max_wal_size TO '{memory_mb // 2}MB';",
        "ALTER SYSTEM SET checkpoint_completion_target TO '0.9';",
        "ALTER SYSTEM SET wal_buffers TO '-1';",
        "ALTER SYSTEM SET listen_addresses TO '*';",
        "ALTER SYSTEM SET max_connections TO '100';",
        "ALTER SYSTEM SET random_page_cost TO '1.1';",
        "ALTER SYSTEM SET effective_io_concurrency TO '200';",
        f"ALTER SYSTEM SET max_worker_processes TO '{cores}';",
        f"ALTER SYSTEM SET max_parallel_workers TO '{cores}';",
        f"ALTER SYSTEM SET max_parallel_workers_per_gather TO '{cores // 2}';",
        f"ALTER SYSTEM SET max_parallel_maintenance_workers TO '{cores // 2}';",
    ]
    execute_with_autocommit(engine, statements)
    pending_restart = reload_configuration(engine)
    if warn_restart:
        if pending_restart is None:
            logger.warning(
                "Restart the database server to make sure the settings are applied.",
            )
        elif pending_restart:
            logger.warning(
                "Restart the database server to apply these settings: "
                f"{', '.join(pending_restart)}",
            )
    return pending_restart


def reload_configuration(engine: Engine, timeout: float = 5.0) -> list[str] | None:
    """
    Reload the server configuration and list the settings pending a restart.

    ``pg_reload_conf()`` only signals the server, which reloads its
    configuration asynchronously: wait until this session has reloaded it
    before reading ``pg_settings``, since ``pending_restart`` is only set by
    the reload.

    This requires elevated permissions: without them, or when the server does
    not reload in time, a warning says so and nothing is listed.

    Parameters
    ----------
    engine : Engine
        The engine of the database to reload.
    timeout : float
        How long to wait for the reload, in seconds.

    Returns
    -------
    list[str] | None
        The names of the settings that only take effect once the database is
        restarted, or ``None`` when the configuration was not reloaded.
    """
    load_time = text("SELECT pg_conf_load_time();")
    with engine.execution_options(isolation_level="AUTOCOMMIT").connect() as conn:
        loaded_at = conn.execute(load_time).scalar_one()
        try:
            conn.execute(text("SELECT pg_reload_conf();"))
        except exc.DBAPIError as e:
            if not is_insufficient_privilege(e):
                raise
            logger.warning(
                "The settings were written, but this role cannot reload the "
                "database configuration (pg_reload_conf): they are not applied.",
            )
            return None
        deadline = time.monotonic() + timeout
        while conn.execute(load_time).scalar_one() == loaded_at:
            if time.monotonic() > deadline:
                message = (
                    f"The database did not reload its configuration within {timeout}s."
                )
                errors = configuration_file_errors(conn)
                if errors:
                    message += (
                        f" Its configuration files have errors: {'; '.join(errors)}"
                    )
                logger.warning(message)
                return None
            time.sleep(0.05)
        pending_restart = conn.execute(
            text(
                "SELECT name FROM pg_settings WHERE pending_restart ORDER BY name;",
            ),
        ).scalars()
        return list(pending_restart)


def configuration_file_errors(conn: Connection) -> list[str]:
    """
    List the errors of the server configuration files.

    A configuration file with a syntax error is not reloaded at all.

    Parameters
    ----------
    conn : Connection
        An autocommit connection to the database.

    Returns
    -------
    list[str]
        The errors, as ``file:line: error``; none when the role may not read
        ``pg_file_settings``.
    """
    try:
        rows = conn.execute(
            text(
                "SELECT sourcefile, sourceline, error FROM pg_file_settings "
                "WHERE error IS NOT NULL ORDER BY seqno;",
            ),
        ).all()
    except exc.DBAPIError as e:
        if not is_insufficient_privilege(e):
            raise
        return []
    return [f"{file}:{line}: {error}" for file, line, error in rows]


def is_insufficient_privilege(error: exc.DBAPIError) -> bool:
    """
    Tell whether a database error is a permission error.

    Parameters
    ----------
    error : DBAPIError
        The error raised by SQLAlchemy.

    Returns
    -------
    bool
        Whether PostgreSQL denied the permission.

    Examples
    --------
    >>> from sqlalchemy import exc
    >>> class DriverError(Exception):
    ...     sqlstate = "42501"
    >>> is_insufficient_privilege(exc.DBAPIError("SELECT 1;", None, DriverError()))
    True
    """
    return getattr(error.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE


def configure_extensions(engine: Engine) -> None:
    """Configure the required extensions."""
    statements = [
        'CREATE EXTENSION IF NOT EXISTS "postgis";',
        'CREATE EXTENSION IF NOT EXISTS "uuid-ossp";',
        'CREATE EXTENSION IF NOT EXISTS "hstore";',
        'CREATE EXTENSION IF NOT EXISTS "pgrouting";',
    ]
    execute_with_autocommit(engine, statements)


def configure_schemas(engine: Engine, pguser: str) -> None:
    """Configure the schemas."""
    statements = [
        f"CREATE SCHEMA IF NOT EXISTS generated AUTHORIZATION {pguser};",
        f"CREATE SCHEMA IF NOT EXISTS received AUTHORIZATION {pguser};",
        f"CREATE SCHEMA IF NOT EXISTS scratch AUTHORIZATION {pguser};",
        (
            f"ALTER ROLE {pguser} SET search_path TO "
            'generated,received,scratch,"$user",public;'
        ),
    ]
    execute_with_autocommit(engine, statements)


def table_exists(engine: Engine, table: str) -> bool:
    """Check whether a table exists or not."""
    query = f"""SELECT EXISTS (
        SELECT FROM information_schema.tables
        WHERE (table_schema = 'generated' OR table_schema = 'received')
        AND table_name = '{table}'
        );
    """
    with engine.connect() as conn:
        res = conn.execute(text(query))
        return bool(res.scalar_one())


def reset_tables(engine: Engine) -> None:
    """
    Delete tables and reset the schemas.

    Required to get the database to a clean state before a new run.
    """
    database_url = engine.engine.url
    pguser = database_url.username
    statements = [
        "DROP SCHEMA IF EXISTS generated CASCADE;",
        "DROP SCHEMA IF EXISTS received CASCADE;",
        "DROP SCHEMA IF EXISTS scratch CASCADE;",
        f"CREATE SCHEMA generated AUTHORIZATION {pguser};",
        f"CREATE SCHEMA received AUTHORIZATION {pguser};",
        f"CREATE SCHEMA scratch AUTHORIZATION {pguser};",
    ]
    execute_with_autocommit(engine, statements)


def sanitize_sql_filename(filename: str) -> str:
    r"""
    Sanitize a filename for use in PostgreSQL commands by escaping special characters.

    This function replaces characters that may cause issues in SQL commands,
    ensuring that the filename is safe for use in a COPY command. The following
    characters are handled:
    - Single quotes (') are escaped as two single quotes ('').
    - Double quotes (") are escaped as two double quotes ("").

    Parameters:
    filename (str): The original filename to be sanitized.

    Returns:
    str: The sanitized filename, safe for use in PostgreSQL commands.

    Examples:
    >>> sanitize_sql_filename("o'fallon.csv")
    "o''fallon.csv"
    >>> sanitize_sql_filename('file "name".csv')
    'file ""name"".csv'
    """
    escape_chars: dict[str, str] = {
        "'": "''",  # Escape single quotes
        '"': '""',  # Escape double quotes
    }

    # Replace special characters
    for char, replacement in escape_chars.items():
        filename = filename.replace(char, replacement)

    return filename
