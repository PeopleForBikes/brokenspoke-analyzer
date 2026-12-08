"""Run external commands: ``git``, ``uv``, each tree's ``bna`` and ``hyperfine``."""

import os
import shlex
import subprocess
from typing import IO
lazy import pathlib
lazy from collections.abc import (
    Mapping,
    Sequence,
)


class ProcessError(RuntimeError):
    """A command whose output was needed failed."""


def describe(args: Sequence[str] | str) -> str:
    """
    Return a command as it would be typed in a shell.

    Parameters:
        args: the command, as a list of arguments or a shell string.

    Returns:
        The command, quoted for a shell.

    Examples:
        >>> describe(["bna", "prepare", "united states", "santa rosa"])
        "bna prepare 'united states' 'santa rosa'"
        >>> describe("bna configure reset && bna compute")
        'bna configure reset && bna compute'
    """
    return args if isinstance(args, str) else shlex.join(args)


def environment(
    overrides: Mapping[str, str] | None = None, remove: Sequence[str] = ()
) -> dict[str, str]:
    """
    Return the current environment, with some variables set and others removed.

    Parameters:
        overrides: the variables to set.
        remove: the variables to remove.

    Returns:
        The environment.

    Examples:
        >>> env = environment({"DATABASE_URL": "x"}, remove=["VIRTUAL_ENV"])
        >>> env["DATABASE_URL"], "VIRTUAL_ENV" in env
        ('x', False)
    """
    env = {**os.environ, **(overrides or {})}
    for name in remove:
        env.pop(name, None)
    return env


def run(
    args: Sequence[str] | str,
    *,
    cwd: pathlib.Path,
    log: pathlib.Path | None,
    env: Mapping[str, str],
) -> int:
    """
    Run a command, appending its output to a log file.

    A string is run through the shell (for ``a && b`` chains); a list is run
    as is. The log's first line for each command is the command itself, after
    ``$``; standard output and standard error follow, interleaved.

    Parameters:
        args: the command, as a list of arguments or a shell string.
        cwd: the working directory.
        log: the log file, created if needed; ``None`` discards the output.
        env: the complete environment of the command.

    Returns:
        The command's exit code; 127 if it cannot be started.
    """
    shell = isinstance(args, str)
    if log is None:
        return start(args, cwd=cwd, env=env, shell=shell, output=subprocess.DEVNULL)
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as f:
        f.write(f"$ {describe(args)}\n")
        f.flush()
        code = start(args, cwd=cwd, env=env, shell=shell, output=f)
        if code == 127:  # noqa: PLR2004
            f.write(f"bna-bench: exit code 127 (command not found?) in {cwd}\n")
    return code


def start(
    args: Sequence[str] | str,
    *,
    cwd: pathlib.Path,
    env: Mapping[str, str],
    shell: bool,
    output: int | IO[str],
) -> int:
    """
    Start a command and wait for it.

    Parameters:
        args: the command.
        cwd: the working directory.
        env: the environment.
        shell: whether to run the command through the shell.
        output: where standard output and standard error go.

    Returns:
        The exit code; 127 if the command cannot be started.
    """
    try:
        completed = subprocess.run(
            args,
            cwd=cwd,
            env=dict(env),
            shell=shell,
            stdout=output,
            stderr=subprocess.STDOUT,
            check=False,
        )
    except OSError:
        return 127
    return completed.returncode


def capture(args: Sequence[str], *, cwd: pathlib.Path) -> str:
    """
    Run a command and return its standard output.

    Parameters:
        args: the command.
        cwd: the working directory.

    Returns:
        The standard output, without its trailing newline.

    Raises:
        ProcessError: the command cannot be started or exits with a non-zero
            code; the message holds the command and its standard error.
    """
    try:
        completed = subprocess.run(
            args, cwd=cwd, capture_output=True, text=True, check=False
        )
    except OSError as e:
        raise ProcessError(f"{describe(args)}: {e.strerror}") from e
    if completed.returncode != 0:
        detail = completed.stderr.strip() or f"exit code {completed.returncode}"
        raise ProcessError(f"{describe(args)}: {detail}")
    return completed.stdout.rstrip("\n")
