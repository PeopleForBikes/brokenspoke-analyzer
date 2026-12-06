"""Test resolving refs and managing the trees, on a throwaway repository."""

from __future__ import annotations

import dataclasses
import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from bna.bench import (
    process,
    trees,
)

if TYPE_CHECKING:
    import pathlib
    from collections.abc import (
        Iterator,
        Mapping,
        Sequence,
    )

    from pytest_mock import MockerFixture

GIT = [
    "git",
    "-c",
    "user.name=bna-bench",
    "-c",
    "user.email=bna-bench@example.invalid",
    "-c",
    "commit.gpgsign=false",
    "-c",
    "init.defaultBranch=main",
]


def git(repo: pathlib.Path, *args: str) -> str:
    """Run git in the repository and return its output."""
    return subprocess.run(
        [*GIT, *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo: pathlib.Path, name: str) -> None:
    """Add a file and commit it."""
    (repo / name).write_text(f"{name}\n")
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", name)


@dataclasses.dataclass
class Repo:
    """A throwaway repository, with a stubbed ``uv sync``."""

    path: pathlib.Path
    work_dir: pathlib.Path
    log: pathlib.Path
    syncs: list[pathlib.Path]
    sync_code: int = 0

    def state(self) -> tuple[str, str]:
        """Return the working tree's status and HEAD."""
        return git(self.path, "status", "--porcelain"), git(
            self.path, "rev-parse", "HEAD"
        )

    def worktrees(self) -> list[str]:
        """Return the folders of the repository's worktrees."""
        return [
            line.removeprefix("worktree ")
            for line in git(self.path, "worktree", "list", "--porcelain").splitlines()
            if line.startswith("worktree ")
        ]


@pytest.fixture
def repo(tmp_path: pathlib.Path, mocker: MockerFixture) -> Iterator[Repo]:
    """
    Build a throwaway repository with local changes that must survive.

    ``main`` has two commits, ``feature`` one more on top, and ``diverged``
    starts from main's first commit. The working tree's changes and HEAD must be
    unchanged after every test (Correctness Property 7).
    """
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q")
    commit(path, "one")
    git(path, "branch", "diverged")
    commit(path, "two")
    git(path, "checkout", "-q", "-b", "feature")
    commit(path, "three")
    git(path, "checkout", "-q", "diverged")
    commit(path, "other")
    git(path, "checkout", "-q", "main")
    (path / "one").write_text("modified\n")
    (path / "untracked").write_text("untracked\n")

    state = Repo(
        path=path, work_dir=tmp_path / "cache", log=tmp_path / "trees.log", syncs=[]
    )
    real_run = process.run

    def fake_run(
        args: Sequence[str] | str,
        *,
        cwd: pathlib.Path,
        log: pathlib.Path | None,
        env: Mapping[str, str],
    ) -> int:
        if isinstance(args, list) and args[:2] == ["uv", "sync"]:
            assert "VIRTUAL_ENV" not in env
            state.syncs.append(cwd)
            if state.sync_code == 0:
                trees.bna_executable(cwd).parent.mkdir(parents=True)
                trees.bna_executable(cwd).write_text("#!/bin/sh\n")
            return state.sync_code
        return real_run(args, cwd=cwd, log=log, env=env)

    mocker.patch.object(process, "run", side_effect=fake_run)
    before = state.state()
    yield state
    assert state.state() == before


def test_repo_root(repo: Repo) -> None:
    """Ensure the root is found from a subfolder."""
    sub = repo.path / "sub"
    sub.mkdir()
    assert trees.repo_root(sub).resolve() == repo.path.resolve()


def test_repo_root_outside_a_repository(tmp_path: pathlib.Path) -> None:
    """Ensure a folder outside any repository is an error."""
    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(trees.TreeError, match="not inside a git repository"):
        trees.repo_root(outside)


def test_resolve(repo: Repo) -> None:
    """Ensure a ref resolves to the full hash of its commit."""
    resolved = trees.resolve("feature", repo.path)
    assert resolved.ref == "feature"
    assert resolved.sha == git(repo.path, "rev-parse", "feature")
    assert len(resolved.sha) == 40


def test_resolve_unknown_ref(repo: Repo) -> None:
    """Ensure a ref that does not resolve is an error naming it."""
    with pytest.raises(trees.TreeError, match="'origin/nope' does not resolve"):
        trees.resolve("origin/nope", repo.path)


def test_ancestor(repo: Repo) -> None:
    """Ensure a candidate on top of the baseline is accepted."""
    main = trees.resolve("main", repo.path)
    trees.check_ancestor(main, trees.resolve("feature", repo.path), repo.path)
    trees.check_ancestor(main, main, repo.path)


@pytest.mark.parametrize(
    ("baseline", "candidate"), [("main", "diverged"), ("feature", "main")]
)
def test_not_an_ancestor(repo: Repo, baseline: str, candidate: str) -> None:
    """Ensure a candidate not built on the baseline must be rebased or merged."""
    with pytest.raises(trees.TreeError, match="rebase"):
        trees.check_ancestor(
            trees.resolve(baseline, repo.path),
            trees.resolve(candidate, repo.path),
            repo.path,
        )


def test_ensure_tree_creates_then_reuses(repo: Repo) -> None:
    """Ensure a tree is created once, then reused without a new sync."""
    feature = trees.resolve("feature", repo.path)
    bna = trees.ensure_tree(feature, repo.work_dir, repo.path, repo.log)
    tree = trees.tree_path(feature, repo.work_dir)
    assert bna == tree / ".venv" / "bin" / "bna"
    assert (tree / "three").read_text() == "three\n"
    assert git(tree, "rev-parse", "HEAD") == feature.sha
    assert trees.marker_path(feature, repo.work_dir).exists()
    assert str(tree.resolve()) in repo.worktrees()
    assert repo.syncs == [tree]
    assert "$ git worktree add --detach" in repo.log.read_text()

    assert trees.ensure_tree(feature, repo.work_dir, repo.path, repo.log) == bna
    assert repo.syncs == [tree]


def test_ensure_tree_rebuilds_without_marker(repo: Repo) -> None:
    """Ensure a tree without its marker is removed and created again."""
    main = trees.resolve("main", repo.path)
    trees.ensure_tree(main, repo.work_dir, repo.path, repo.log)
    trees.marker_path(main, repo.work_dir).unlink()
    (trees.tree_path(main, repo.work_dir) / "leftover").write_text("x")
    trees.ensure_tree(main, repo.work_dir, repo.path, repo.log)
    assert len(repo.syncs) == 2
    assert not (trees.tree_path(main, repo.work_dir) / "leftover").exists()
    assert trees.marker_path(main, repo.work_dir).exists()


def test_failed_sync_is_an_error_and_never_reused(repo: Repo) -> None:
    """Ensure a failed sync names the ref, leaves no marker, and is retried."""
    feature = trees.resolve("feature", repo.path)
    repo.sync_code = 1
    with pytest.raises(trees.TreeError, match=r"feature \(.{7}\).*trees\.log"):
        trees.ensure_tree(feature, repo.work_dir, repo.path, repo.log)
    assert not trees.marker_path(feature, repo.work_dir).exists()
    repo.sync_code = 0
    trees.ensure_tree(feature, repo.work_dir, repo.path, repo.log)
    assert len(repo.syncs) == 2
    assert trees.marker_path(feature, repo.work_dir).exists()


def test_clean_removes_only_its_trees(repo: Repo, tmp_path: pathlib.Path) -> None:
    """Ensure clean removes the bench's worktrees and work directory only."""
    other = tmp_path / "other-worktree"
    git(repo.path, "worktree", "add", "-q", "--detach", str(other), "main")
    for ref in ("main", "feature"):
        trees.ensure_tree(
            trees.resolve(ref, repo.path), repo.work_dir, repo.path, repo.log
        )
    assert len(repo.worktrees()) == 4
    trees.clean(repo.work_dir, repo.path)
    assert not repo.work_dir.exists()
    assert repo.worktrees() == [str(repo.path.resolve()), str(other.resolve())]


def test_clean_without_work_dir(repo: Repo) -> None:
    """Ensure cleaning a missing work directory does nothing."""
    trees.clean(repo.work_dir, repo.path)
    assert not repo.work_dir.exists()


def test_clean_stops_on_a_worktree_it_cannot_remove(repo: Repo) -> None:
    """Ensure a locked worktree is named, and the work directory kept."""
    main = trees.resolve("main", repo.path)
    trees.ensure_tree(main, repo.work_dir, repo.path, repo.log)
    tree = trees.tree_path(main, repo.work_dir)
    git(repo.path, "worktree", "lock", str(tree))
    with pytest.raises(trees.TreeError, match=main.sha):
        trees.clean(repo.work_dir, repo.path)
    assert tree.is_dir()
    assert trees.marker_path(main, repo.work_dir).exists()
    git(repo.path, "worktree", "unlock", str(tree))
    trees.clean(repo.work_dir, repo.path)
    assert not repo.work_dir.exists()


def test_clean_reports_a_folder_it_cannot_delete(
    repo: Repo, mocker: MockerFixture
) -> None:
    """Ensure a failing deletion is a TreeError, not a traceback."""
    (repo.work_dir / "runs").mkdir(parents=True)
    mocker.patch.object(shutil, "rmtree", side_effect=PermissionError(13, "denied"))
    with pytest.raises(trees.TreeError, match="cannot be fully removed: denied"):
        trees.clean(repo.work_dir, repo.path)


def test_clean_refuses_an_unrelated_folder(repo: Repo) -> None:
    """Ensure a folder holding other files is left untouched."""
    repo.work_dir.mkdir()
    (repo.work_dir / "notes.txt").write_text("keep me\n")
    (repo.work_dir / "runs").mkdir()
    with pytest.raises(trees.TreeError, match=r"notes\.txt"):
        trees.clean(repo.work_dir, repo.path)
    assert (repo.work_dir / "notes.txt").exists()
