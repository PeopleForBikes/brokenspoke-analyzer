"""Locate the work directory, and name the folder of each run."""

lazy import datetime
lazy import pathlib

import platformdirs

lazy from bna.bench.trees import Commit

APP_NAME = "bna-bench"

# The folder of the work directory holding the prepared inputs, shared by runs.
INPUTS = "inputs"


class WorkDirError(ValueError):
    """The work directory cannot be used."""


def default_work_dir() -> pathlib.Path:
    """
    Return the default work directory, the ``bna-bench`` user cache folder.

    Returns:
        ``~/Library/Caches/bna-bench`` on macOS, ``~/.cache/bna-bench`` on
        Linux.
    """
    return platformdirs.user_cache_path(APP_NAME)


def check_outside(work_dir: pathlib.Path, repo_root: pathlib.Path) -> None:
    """
    Refuse a work directory inside the repository's working tree.

    Both paths are resolved first, so a symbolic link does not hide it.

    Parameters:
        work_dir: the work directory.
        repo_root: the root of the repository's working tree.

    Raises:
        WorkDirError: the work directory is the repository root or below it.
    """
    resolved = work_dir.expanduser().resolve()
    root = repo_root.resolve()
    if resolved.is_relative_to(root):
        raise WorkDirError(
            f"the work directory {work_dir} is inside the repository {repo_root}: "
            "the repository's linters and formatters would process the trees. "
            "Choose a folder outside it, or leave --work-dir out to use "
            f"{default_work_dir()}."
        )


def run_dir_name(
    started: datetime.datetime, baseline: Commit, candidate: Commit
) -> str:
    """
    Name a run's folder after its start time and both commits.

    Parameters:
        started: when the run started.
        baseline: the baseline commit.
        candidate: the candidate commit.

    Returns:
        ``<YYYYmmdd-HHMMSS>-<baseline7>-<candidate7>``.

    Examples:
        >>> from bna.bench.trees import Commit
        >>> run_dir_name(
        ...     datetime.datetime(2026, 12, 5, 14, 3, 9),
        ...     Commit("main", "c60acd2a5e0f"),
        ...     Commit("feature", "ba38cdb11111"),
        ... )
        '20261205-140309-c60acd2-ba38cdb'
    """
    return f"{started:%Y%m%d-%H%M%S}-{baseline.short}-{candidate.short}"


def new_run_dir(
    work_dir: pathlib.Path,
    baseline: Commit,
    candidate: Commit,
    started: datetime.datetime,
) -> pathlib.Path:
    """
    Create the folder of a new run, under ``<work-dir>/runs/``.

    Parameters:
        work_dir: the work directory.
        baseline: the baseline commit.
        candidate: the candidate commit.
        started: when the run started.

    Returns:
        The new, empty folder.

    Raises:
        WorkDirError: the folder cannot be created, or already exists.
    """
    run_dir = work_dir / "runs" / run_dir_name(started, baseline, candidate)
    try:
        run_dir.mkdir(parents=True)
    except FileExistsError as e:
        raise WorkDirError(f"{run_dir} already exists") from e
    except OSError as e:
        raise WorkDirError(f"{run_dir} cannot be created: {e.strerror}") from e
    return run_dir
