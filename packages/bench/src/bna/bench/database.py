"""
Reach, configure and inspect the database given by ``DATABASE_URL``.

The bench never starts, stops or restarts the database: a person started it.
It configures it like ``bna configure custom`` does, which reloads its
configuration, then records which of the settings written are actually in
effect: those that need a restart are not (see #1331).
"""

import enum
import re

import sqlalchemy
from sqlalchemy.exc import (
    ArgumentError,
    SQLAlchemyError,
)

from bna.bench.report import Setting
from bna.lib.database import dbcore

START_HINT = (
    "start one with `just compose-up`, then set DATABASE_URL "
    "or add it to the repository's .env file"
)

# Read what `ALTER SYSTEM` wrote, and what the server has in effect.
SETTINGS_QUERY = """
SELECT
    f.name,
    f.setting AS written,
    s.setting AS in_effect,
    s.unit,
    s.context,
    s.pending_restart,
    current_setting(f.name) AS shown
FROM pg_file_settings AS f
INNER JOIN pg_settings AS s USING (name)
WHERE f.sourcefile LIKE '%postgresql.auto.conf'
ORDER BY f.name
"""

# Sizes in bytes, and durations in milliseconds, of PostgreSQL's units.
MEMORY_UNITS = {"B": 1, "kB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}
TIME_UNITS = {
    "us": 0.001,
    "ms": 1,
    "s": 1000,
    "min": 60_000,
    "h": 3_600_000,
    "d": 86_400_000,
}
UNIT_VALUE = re.compile(r"(?P<number>-?\d+(?:\.\d+)?)\s*(?P<unit>[a-zA-Z]+)?")
BOOLEANS = {
    "on": True,
    "true": True,
    "yes": True,
    "1": True,
    "off": False,
    "false": False,
    "no": False,
    "0": False,
}


class DatabaseError(RuntimeError):
    """The database cannot be reached or configured."""


class SettingStatus(enum.StrEnum):
    """Whether a written setting is in effect."""

    APPLIED = "applied"
    NOT_APPLIED = "not applied"
    WAITING_FOR_RESTART = "waiting for a restart"


def redact(database_url: str) -> str:
    """
    Hide the password of a database URL.

    Parameters:
        database_url: the URL.

    Returns:
        The URL with its password masked, or a placeholder if it cannot be
        parsed.

    Examples:
        >>> redact("postgresql://postgres:secret@localhost:5432/postgres")
        'postgresql://postgres:***@localhost:5432/postgres'
    """
    try:
        return sqlalchemy.make_url(database_url).render_as_string(hide_password=True)
    except ArgumentError:
        return "<unparsable DATABASE_URL>"


def connect(database_url: str | None) -> sqlalchemy.Engine:
    """
    Create an engine for the database, after checking that it is reachable.

    Parameters:
        database_url: the database URL, usually ``DATABASE_URL``.

    Returns:
        The engine.

    Raises:
        DatabaseError: the URL is not set, or the database cannot be reached;
            the message says how to start one.
    """
    if not database_url:
        raise DatabaseError(f"DATABASE_URL is not set: {START_HINT}")
    try:
        engine = dbcore.create_psycopg_engine(database_url)
        with engine.connect() as conn:
            conn.execute(sqlalchemy.text("SELECT 1"))
    except (SQLAlchemyError, ValueError) as e:
        cause = getattr(e, "orig", None) or e
        reason = (str(cause).strip().splitlines() or [type(cause).__name__])[0]
        raise DatabaseError(
            f"cannot reach the database at {redact(database_url)} "
            f"({reason}): {START_HINT}"
        ) from e
    return engine


def check_reachable(database_url: str | None) -> None:
    """
    Check that the database is reachable.

    Parameters:
        database_url: the database URL, usually ``DATABASE_URL``.

    Raises:
        DatabaseError: the URL is not set, or the database cannot be reached.
    """
    connect(database_url).dispose()


def configure(database_url: str, cores: int, memory_mb: int) -> None:
    """
    Configure the database like ``bna configure custom`` does.

    The settings are written with ``ALTER SYSTEM`` and the configuration is
    reloaded, but the server is not restarted, so the settings that need a
    restart are not in effect (see ``settings_snapshot``).

    Parameters:
        database_url: the database URL.
        cores: the number of cores to configure for.
        memory_mb: the memory to configure for, in MB.

    Raises:
        DatabaseError: the URL has no user, or the configuration fails.
    """
    engine = connect(database_url)
    user = engine.url.username
    if not user:
        raise DatabaseError(f"DATABASE_URL has no user: {redact(database_url)}")
    try:
        dbcore.configure_db(engine, cores, memory_mb, user)
    except SQLAlchemyError as e:
        raise DatabaseError(f"cannot configure the database: {e}") from e
    finally:
        engine.dispose()


def to_base_unit(value: str, unit: str | None) -> float | None:
    """
    Convert a setting's value to the setting's own unit.

    Parameters:
        value: the value, with or without a unit (``32MB``, ``4096``, ``1min``).
        unit: the setting's unit, as ``pg_settings.unit`` gives it (``kB``,
            ``8kB``, ``ms``…), or ``None``.

    Returns:
        The value in the setting's unit, or ``None`` if it is not a number.

    Examples:
        >>> to_base_unit("32MB", "kB")
        32768.0
        >>> to_base_unit("1024MB", "8kB")
        131072.0
        >>> to_base_unit("1min", "s")
        60.0
        >>> to_base_unit("4096", "kB")
        4096.0
        >>> to_base_unit("1.1", None)
        1.1
        >>> to_base_unit("*", None)
    """
    match = UNIT_VALUE.fullmatch(value.strip())
    if match is None:
        return None
    number = float(match["number"])
    value_unit = match["unit"]
    if value_unit is None or unit is None:
        return number
    base = re.fullmatch(r"(?P<factor>\d+)?(?P<unit>[a-zA-Z]+)", unit)
    if base is None:
        return None
    factor = float(base["factor"] or 1)
    for units in (MEMORY_UNITS, TIME_UNITS):
        if value_unit in units and base["unit"] in units:
            return number * units[value_unit] / (units[base["unit"]] * factor)
    return None


def values_match(written: str, in_effect: str, unit: str | None) -> bool:
    """
    Tell whether a written value equals the value in effect.

    Parameters:
        written: the value written by ``ALTER SYSTEM``.
        in_effect: ``pg_settings.setting``, in the setting's unit.
        unit: the setting's unit.

    Returns:
        Whether they are the same value.

    Examples:
        >>> values_match("32MB", "32768", "kB")
        True
        >>> values_match("on", "true", None)
        True
        >>> values_match("*", "*", None)
        True
        >>> values_match("200", "16", None)
        False
    """
    a = to_base_unit(written, unit)
    b = to_base_unit(in_effect, unit)
    if a is not None and b is not None:
        return abs(a - b) <= 1e-9 * max(abs(a), abs(b), 1.0)
    w, e = written.strip().lower(), in_effect.strip().lower()
    if w in BOOLEANS and e in BOOLEANS:
        return BOOLEANS[w] == BOOLEANS[e]
    return w == e


def setting_status(
    written: str,
    in_effect: str,
    unit: str | None,
    *,
    restart_needed: bool,
) -> SettingStatus:
    """
    Tell whether a written setting is in effect.

    A written ``-1`` asks PostgreSQL to tune the setting itself
    (``wal_buffers``), so whatever value is in effect counts as applied.

    Parameters:
        written: the value written by ``ALTER SYSTEM``.
        in_effect: ``pg_settings.setting``, in the setting's unit.
        unit: the setting's unit.
        restart_needed: whether only a restart can apply the setting
            (``postmaster`` context, or ``pending_restart``).

    Returns:
        The status.

    Examples:
        >>> setting_status("32MB", "4096", "kB", restart_needed=False)
        <SettingStatus.NOT_APPLIED: 'not applied'>
        >>> setting_status("1024MB", "16384", "8kB", restart_needed=True)
        <SettingStatus.WAITING_FOR_RESTART: 'waiting for a restart'>
        >>> setting_status("-1", "512", "8kB", restart_needed=True)
        <SettingStatus.APPLIED: 'applied'>
    """
    if written.strip() == "-1" or values_match(written, in_effect, unit):
        return SettingStatus.APPLIED
    if restart_needed:
        return SettingStatus.WAITING_FOR_RESTART
    return SettingStatus.NOT_APPLIED


def settings_snapshot(database_url: str) -> tuple[Setting, ...] | None:
    """
    Read every setting written to ``postgresql.auto.conf``, and its status.

    No list of settings is kept in code: whatever ``bna configure`` wrote is
    read back.

    Parameters:
        database_url: the database URL.

    Returns:
        The settings by name, or ``None`` if they cannot be read (for example,
        a user without the ``pg_read_all_settings`` role).
    """
    try:
        engine = dbcore.create_psycopg_engine(database_url)
    except SQLAlchemyError, ValueError:
        return None
    try:
        with engine.connect() as conn:
            rows = conn.execute(sqlalchemy.text(SETTINGS_QUERY)).mappings().all()
    except SQLAlchemyError:
        return None
    finally:
        engine.dispose()
    return tuple(
        Setting(
            name=row["name"],
            written=row["written"],
            in_effect=row["shown"],
            status=setting_status(
                row["written"],
                row["in_effect"],
                row["unit"],
                restart_needed=row["context"] == "postmaster"
                or bool(row["pending_restart"]),
            ),
        )
        for row in rows
    )
