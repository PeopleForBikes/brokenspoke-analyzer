"""
Resolve the refs to compare, and manage one ``git worktree`` per commit.

Nothing here checks out, stashes or fetches anything: the user's working tree is
never touched, and refs resolve from the local repository only.
"""

import dataclasses
import pathlib
import shutil

from bna.bench import (
    process,
    workdir,
)

TREES = "trees"

# What a work directory holds: the trees, the runs, and the prepared inputs.
WORK_DIR_ENTRIES = frozenset({TREES, "runs", workdir.INPUTS})


class TreeError(RuntimeError):
    """A ref cannot be resolved, or its tree cannot be created."""


@dataclasses.dataclass(frozen=True)
class Commit:
    """
    A ref and the commit it resolved to.

    Parameters:
        ref: the ref as the user gave it.
        sha: the full commit hash.
    """

    ref: str
    sha: str

    @property
    def short(self) -> str:
        """
        Return the abbreviated commit hash.

        Returns:
            The first seven characters of the hash.

        Examples:
            >>> Commit("main", "c60acd2a5e0f").short
            'c60acd2'
        """
        return self.sha[:7]


def repo_root(cwd: pathlib.Path | None = None) -> pathlib.Path:
    """
    Return the root of the repository's working tree.

    Parameters:
        cwd: a folder inside the repository; the current directory by default.

    Returns:
        The root of the working tree.

    Raises:
        TreeError: the folder is not inside a git repository.
    """
    try:
        root = process.capture(
            ["git", "rev-parse", "--show-toplevel"], cwd=cwd or pathlib.Path.cwd()
        )
    except process.ProcessError as e:
        raise TreeError(f"not inside a git repository: {e}") from e
    return pathlib.Path(root)


def resolve(ref: str, repo: pathlib.Path) -> Commit:
    """
    Resolve a ref to a commit of the local repository, without fetching.

    Parameters:
        ref: a branch, tag, commit hash or any other git revision.
        repo: the repository.

    Returns:
        The ref and its commit.

    Raises:
        TreeError: the ref does not resolve to a commit.
    """
    try:
        sha = process.capture(
            ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd=repo
        )
    except process.ProcessError as e:
        raise TreeError(
            f"{ref!r} does not resolve to a commit of the local repository; "
            "fetch it first (bna-bench never fetches)"
        ) from e
    return Commit(ref=ref, sha=sha)


def check_ancestor(baseline: Commit, candidate: Commit, repo: pathlib.Path) -> None:
    """
    Require the baseline to be an ancestor of the candidate.

    Parameters:
        baseline: the baseline commit.
        candidate: the candidate commit.
        repo: the repository.

    Raises:
        TreeError: the baseline is not an ancestor of the candidate, or git
            fails.
    """
    code = process.run(
        ["git", "merge-base", "--is-ancestor", baseline.sha, candidate.sha],
        cwd=repo,
        log=None,
        env=process.environment(),
    )
    if code == 1:
        raise TreeError(
            f"{baseline.ref} ({baseline.short}) is not an ancestor of "
            f"{candidate.ref} ({candidate.short}): rebase {candidate.ref} on "
            f"{baseline.ref}, or merge {baseline.ref} into it, so that the "
            "comparison shows only the candidate's changes"
        )
    if code != 0:
        raise TreeError(
            f"git merge-base failed on {baseline.ref} and {candidate.ref} "
            f"(exit code {code})"
        )


def tree_path(commit: Commit, work_dir: pathlib.Path) -> pathlib.Path:
    """
    Return the folder of a commit's tree.

    Parameters:
        commit: the commit.
        work_dir: the work directory.

    Returns:
        ``<work-dir>/trees/<sha>``.
    """
    return work_dir / TREES / commit.sha


def marker_path(commit: Commit, work_dir: pathlib.Path) -> pathlib.Path:
    """
    Return the marker of a complete tree, written next to it.

    The marker sits beside the tree, not in it, so that ``git worktree remove``
    never meets an untracked file it would refuse to delete.

    Parameters:
        commit: the commit.
        work_dir: the work directory.

    Returns:
        ``<work-dir>/trees/<sha>.ready``.
    """
    return work_dir / TREES / f"{commit.sha}.ready"


def bna_executable(tree: pathlib.Path) -> pathlib.Path:
    """
    Return the ``bna`` console script of a tree's virtual environment.

    Parameters:
        tree: the tree.

    Returns:
        The path of ``bna`` in the tree's ``.venv``.
    """
    return tree / ".venv" / "bin" / "bna"


def remove_tree(
    tree: pathlib.Path, repo: pathlib.Path, log: pathlib.Path | None
) -> None:
    """
    Remove a worktree, then prune.

    A folder git does not know of (the leftover of a failed ``git worktree
    add``) is deleted; a registered worktree git cannot remove is left in place.

    Parameters:
        tree: the worktree's folder.
        repo: the repository.
        log: the log file; ``None`` discards git's output.

    Raises:
        TreeError: the leftover folder cannot be deleted.
    """
    env = process.environment()
    if tree.exists():
        process.run(
            ["git", "worktree", "remove", "--force", str(tree)],
            cwd=repo,
            log=log,
            env=env,
        )
    if tree.exists() and tree.resolve() not in registered_worktrees(repo):
        try:
            shutil.rmtree(tree)
        except OSError as e:
            raise TreeError(f"{tree} cannot be removed: {e.strerror}") from e
    process.run(["git", "worktree", "prune"], cwd=repo, log=log, env=env)


def ensure_tree(
    commit: Commit, work_dir: pathlib.Path, repo: pathlib.Path, log: pathlib.Path
) -> pathlib.Path:
    """
    Return the ``bna`` executable of a commit's tree, creating the tree if needed.

    A tree whose marker exists is reused as it is. Otherwise any leftover of an
    earlier attempt is removed, a detached worktree of the commit is added, its
    virtual environment is synced from its own lock file, and the marker is
    written last, so that an incomplete tree is never reused.

    Parameters:
        commit: the commit.
        work_dir: the work directory.
        repo: the repository.
        log: the log file of the git and uv commands.

    Returns:
        The tree's ``bna`` executable.

    Raises:
        TreeError: the worktree or its virtual environment cannot be created.
    """
    tree = tree_path(commit, work_dir)
    marker = marker_path(commit, work_dir)
    if marker.exists() and tree.is_dir():
        return bna_executable(tree)
    marker.unlink(missing_ok=True)
    tree.parent.mkdir(parents=True, exist_ok=True)
    remove_tree(tree, repo, log)
    env = process.environment()
    code = process.run(
        ["git", "worktree", "add", "--detach", str(tree), commit.sha],
        cwd=repo,
        log=log,
        env=env,
    )
    if code != 0:
        raise TreeError(
            f"the tree of {commit.ref} ({commit.short}) cannot be created; see {log}"
        )
    code = process.run(
        ["uv", "sync", "--frozen", "--all-packages"],
        cwd=tree,
        log=log,
        env=process.environment(remove=["VIRTUAL_ENV"]),
    )
    if code != 0:
        raise TreeError(
            f"the virtual environment of {commit.ref} ({commit.short}) cannot be "
            f"created; see {log}"
        )
    marker.write_text(f"{commit.sha}\n", encoding="utf-8")
    return bna_executable(tree)


def registered_worktrees(repo: pathlib.Path) -> set[pathlib.Path]:
    """
    List the worktrees git knows of.

    Parameters:
        repo: the repository.

    Returns:
        Their folders, resolved.

    Raises:
        TreeError: git fails.
    """
    try:
        listing = process.capture(["git", "worktree", "list", "--porcelain"], cwd=repo)
    except process.ProcessError as e:
        raise TreeError(str(e)) from e
    return {
        pathlib.Path(line.removeprefix("worktree ")).resolve()
        for line in listing.splitlines()
        if line.startswith("worktree ")
    }


def check_work_dir(work_dir: pathlib.Path) -> None:
    """
    Refuse a folder holding anything but the bench's own folders.

    A missing folder passes. This keeps a mistyped ``--work-dir`` from
    deleting an unrelated folder.

    Parameters:
        work_dir: the work directory.

    Raises:
        TreeError: the folder is not a bench work directory.
    """
    if not work_dir.exists():
        return
    unexpected = sorted(
        p.name
        for p in work_dir.iterdir()
        if p.name not in WORK_DIR_ENTRIES and not p.name.startswith(".")
    )
    if unexpected:
        raise TreeError(
            f"{work_dir} does not look like a bna-bench work directory (it holds "
            f"{', '.join(unexpected[:5])}); nothing was removed"
        )


def clean(work_dir: pathlib.Path, repo: pathlib.Path) -> None:
    """
    Remove every tree of the work directory, then the work directory itself.

    Only the worktrees under ``<work-dir>/trees/`` are removed; the
    repository's other worktrees are left alone. A work directory holding
    anything but the bench's own folders is refused (see `check_work_dir`).

    Parameters:
        work_dir: the work directory.
        repo: the repository.

    Raises:
        TreeError: the folder is not a bench work directory, or a worktree
            cannot be removed; the rest of the work directory is then kept.
    """
    check_work_dir(work_dir)
    if not work_dir.exists():
        return
    trees = work_dir / TREES
    if trees.is_dir():
        for tree in sorted(p for p in trees.iterdir() if p.is_dir()):
            remove_tree(tree, repo, None)
            if tree.exists():
                raise TreeError(
                    f"the worktree {tree} cannot be removed; remove it with "
                    "`git worktree remove --force`, then run clean again"
                )
    process.run(
        ["git", "worktree", "prune"], cwd=repo, log=None, env=process.environment()
    )
    try:
        shutil.rmtree(work_dir)
    except OSError as e:
        raise TreeError(f"{work_dir} cannot be fully removed: {e.strerror}") from e
