"""Test the work directory and run folders."""

import datetime
lazy import pathlib

import platformdirs
import pytest

from bna.bench import workdir
from bna.bench.trees import Commit

BASELINE = Commit("main", "c60acd2a5e0f0000")
CANDIDATE = Commit("feature/x", "ba38cdb111110000")
STARTED = datetime.datetime(2026, 12, 5, 14, 3, 9, tzinfo=datetime.UTC)


def test_default_is_the_user_cache_folder() -> None:
    """Ensure the default is platformdirs' ``bna-bench`` cache folder."""
    assert workdir.default_work_dir() == platformdirs.user_cache_path("bna-bench")
    assert workdir.default_work_dir().name == "bna-bench"


@pytest.mark.parametrize("inside", [".", "sub", "sub/deeper"])
def test_inside_the_repository_is_refused(tmp_path: pathlib.Path, inside: str) -> None:
    """Ensure the repository root and anything below it is refused."""
    repo = tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(workdir.WorkDirError, match="linters and formatters"):
        workdir.check_outside(repo / inside, repo)


def test_inside_through_a_symlink_is_refused(tmp_path: pathlib.Path) -> None:
    """Ensure a symbolic link pointing into the repository is refused."""
    repo = tmp_path / "repo"
    (repo / "cache").mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(repo / "cache")
    with pytest.raises(workdir.WorkDirError):
        workdir.check_outside(link, repo)


def test_outside_is_accepted(tmp_path: pathlib.Path) -> None:
    """Ensure a sibling folder, even with a common name prefix, is accepted."""
    repo = tmp_path / "repo"
    repo.mkdir()
    workdir.check_outside(tmp_path / "repo-bench", repo)
    workdir.check_outside(tmp_path / "cache", repo)


def test_new_run_dir_is_named_after_time_and_commits(tmp_path: pathlib.Path) -> None:
    """Ensure the run folder is created with its date, time and commits."""
    run_dir = workdir.new_run_dir(tmp_path, BASELINE, CANDIDATE, STARTED)
    assert run_dir == tmp_path / "runs" / "20261205-140309-c60acd2-ba38cdb"
    assert run_dir.is_dir()
    with pytest.raises(workdir.WorkDirError, match="already exists"):
        workdir.new_run_dir(tmp_path, BASELINE, CANDIDATE, STARTED)
