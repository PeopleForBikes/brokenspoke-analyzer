"""
Time both trees, with hyperfine when it is installed, or a built-in timer.

Both timers follow the same protocol: for each order (baseline then candidate,
then candidate then baseline) and for each tree in that order, one untimed
warm-up run, then the timed runs; each run, the warm-up included, is preceded
by an untimed preparation. Statistics are computed in one place,
``summarise``, so that both timers' figures compare. No figure is ever labelled:
the reader judges the difference against the noise.
"""

import dataclasses
import json
import shlex
import shutil
import statistics
import time
from typing import (
    ClassVar,
    Protocol,
)
lazy import pathlib
lazy from collections.abc import (
    Mapping,
    Sequence,
)

from bna.bench import (
    pipeline,
    process,
)
from bna.bench.report import (
    OrderTiming,
    Timing,
)
lazy from bna.bench.cities import City

HYPERFINE = "hyperfine"
HYPERFINE_MISSING = (
    "hyperfine is not installed: the runs are timed with the built-in timer "
    "(time.perf_counter), which follows the same protocol. Install hyperfine "
    "for its JSON exports."
)

# The orders, and the trees each runs, in turn.
ORDERS = (("A-B", ("baseline", "candidate")), ("B-A", ("candidate", "baseline")))


class TimingError(RuntimeError):
    """A preparation or a timed run failed."""


@dataclasses.dataclass(frozen=True)
class Job:
    """
    What to time in one tree.

    Parameters:
        prepare: the untimed preparation, a shell command.
        command: the timed command: a list for one process, or a shell string.
        cwd: the tree.
        env: the environment.
        log: the log file.
        export: where hyperfine writes its JSON export.
    """

    prepare: str
    command: Sequence[str] | str
    cwd: pathlib.Path
    env: Mapping[str, str]
    log: pathlib.Path
    export: pathlib.Path


class Timer(Protocol):
    """Times a job: one warm-up, then ``runs`` timed runs."""

    name: str
    warning: str | None

    def time(self, job: Job, runs: int) -> list[float]:
        """
        Time a job.

        Parameters:
            job: the job.
            runs: the number of timed runs.

        Returns:
            The wall-clock seconds of each timed run.

        Raises:
            TimingError: a preparation or a run failed.
        """
        ...


def shell(commands: Sequence[Sequence[str]]) -> str:
    """
    Chain commands into one shell string, each quoted, with ``&&``.

    Parameters:
        commands: the commands.

    Returns:
        The shell string.

    Examples:
        >>> shell([["bna", "configure", "reset"], ["bna", "compute", "santa rosa"]])
        "bna configure reset && bna compute 'santa rosa'"
    """
    return " && ".join(shlex.join(c) for c in commands)


def read_hyperfine(export: pathlib.Path) -> list[float]:
    """
    Read the wall-clock time of each timed run from a hyperfine 2.0 export.

    Parameters:
        export: the JSON file of ``--export-json``.

    Returns:
        The wall-clock seconds of each run.

    Raises:
        TimingError: the file cannot be read, or has not hyperfine 2.0's layout.
    """
    try:
        document = json.loads(export.read_text(encoding="utf-8"))
        return [
            float(m["time_wall_clock"]["value"])
            for m in document["results"][0]["measurements"]
        ]
    except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
        raise TimingError(f"{export}: not a hyperfine 2.0 export ({e!r})") from e


@dataclasses.dataclass(frozen=True)
class HyperfineTimer:
    """Time with hyperfine, keeping its JSON export."""

    name: ClassVar[str] = HYPERFINE
    warning: str | None = None

    def arguments(self, job: Job, runs: int) -> list[str]:
        """
        Build the hyperfine command of a job.

        A single process runs without a shell (``-N``); a shell string needs
        ``-S``, since hyperfine 2.0 refuses unquoted shell syntax otherwise.
        The preparation always goes through the shell.

        Parameters:
            job: the job.
            runs: the number of timed runs.

        Returns:
            The command.
        """
        mode, command = (
            ("-S", job.command)
            if isinstance(job.command, str)
            else ("-N", shlex.join(job.command))
        )
        return [
            HYPERFINE,
            mode,
            "--warmup",
            "1",
            "--runs",
            str(runs),
            "--show-output",
            "--prepare",
            job.prepare,
            "--export-json",
            str(job.export),
            command,
        ]

    def time(self, job: Job, runs: int) -> list[float]:
        """
        Time a job with hyperfine.

        Parameters:
            job: the job.
            runs: the number of timed runs.

        Returns:
            The wall-clock seconds of each timed run.

        Raises:
            TimingError: hyperfine failed, or its export cannot be read.
        """
        job.export.parent.mkdir(parents=True, exist_ok=True)
        code = process.run(
            self.arguments(job, runs), cwd=job.cwd, log=job.log, env=job.env
        )
        if code != 0:
            raise TimingError(f"hyperfine failed (exit code {code}); see {job.log}")
        return read_hyperfine(job.export)


@dataclasses.dataclass(frozen=True)
class PerfCounterTimer:
    """Time with ``time.perf_counter``, when hyperfine is not installed."""

    name: ClassVar[str] = "built-in (time.perf_counter)"
    warning: str | None = None

    def step(self, job: Job, args: Sequence[str] | str, what: str) -> None:
        """
        Run one step of a job, raising if it fails.

        Parameters:
            job: the job.
            args: the command.
            what: what the step is, for the error message.

        Raises:
            TimingError: the step failed.
        """
        code = process.run(args, cwd=job.cwd, log=job.log, env=job.env)
        if code != 0:
            raise TimingError(f"the {what} failed (exit code {code}); see {job.log}")

    def time(self, job: Job, runs: int) -> list[float]:
        """
        Time a job with ``time.perf_counter``.

        Parameters:
            job: the job.
            runs: the number of timed runs.

        Returns:
            The wall-clock seconds of each timed run.

        Raises:
            TimingError: a preparation or a run failed.
        """
        self.step(job, job.prepare, "preparation")
        self.step(job, job.command, "warm-up run")
        seconds = []
        for _ in range(runs):
            self.step(job, job.prepare, "preparation")
            start = time.perf_counter()
            self.step(job, job.command, "timed run")
            seconds.append(time.perf_counter() - start)
        return seconds


def select_timer() -> HyperfineTimer | PerfCounterTimer:
    """
    Choose hyperfine when it is installed, the built-in timer otherwise.

    Returns:
        The timer; the built-in one carries the warning to show once.
    """
    if shutil.which(HYPERFINE):
        return HyperfineTimer()
    return PerfCounterTimer(warning=HYPERFINE_MISSING)


def summarise(seconds: Sequence[float]) -> Timing:
    """
    Summarise timed runs: mean, sample standard deviation, number of runs.

    Parameters:
        seconds: the wall-clock seconds of each run.

    Returns:
        The summary; the deviation is 0 for a single run.

    Examples:
        >>> summarise([14.0, 15.0, 16.0])
        Timing(mean=15.0, stdev=1.0, runs=3)
    """
    return Timing(
        mean=statistics.fmean(seconds),
        stdev=statistics.stdev(seconds) if len(seconds) > 1 else 0.0,
        runs=len(seconds),
    )


def job_for(
    bna: pathlib.Path,
    city: City,
    data_dir: pathlib.Path,
    options: pipeline.AnalysisOptions,
    *,
    full_pipeline: bool,
    scratch: pathlib.Path,
) -> tuple[str, Sequence[str] | str]:
    """
    Build the preparation and the timed command of one tree.

    Parameters:
        bna: the tree's ``bna`` executable.
        city: the city.
        data_dir: the data folder shared by both trees.
        options: the analysis options.
        full_pipeline: time import, compute and export instead of compute.
        scratch: where the full pipeline exports, apart from the compared
            exports.

    Returns:
        The preparation, and the timed command.
    """
    reset = pipeline.reset_command(bna)
    imports = pipeline.import_command(bna, city, data_dir, options)
    compute = pipeline.compute_command(bna, city, data_dir, options)
    if full_pipeline:
        export = pipeline.export_command(bna, scratch)
        return shell([reset]), shell([imports, compute, export])
    return shell([reset, imports]), compute


def time_city(
    trees: Mapping[str, pathlib.Path],
    city: City,
    city_dir: pathlib.Path,
    data_dir: pathlib.Path,
    options: pipeline.AnalysisOptions,
    *,
    timer: HyperfineTimer | PerfCounterTimer,
    runs: int,
    full_pipeline: bool,
) -> tuple[OrderTiming, ...]:
    """
    Time both trees on a city, in both orders.

    Parameters:
        trees: the ``bna`` executable of the ``baseline`` and the
            ``candidate``.
        city: the city.
        city_dir: the city's folder in the run (logs and exports).
        data_dir: the data folder of the prepared inputs.
        options: the analysis options.
        timer: the timer.
        runs: the number of timed runs per tree and per order.
        full_pipeline: time import, compute and export instead of compute.

    Returns:
        The timings of the order A-B, then B-A.

    Raises:
        TimingError: a preparation or a run failed.
    """
    timings = []
    for order, sides in ORDERS:
        seconds: dict[str, list[float]] = {}
        for side in sides:
            bna = trees[side]
            scratch = city_dir / "timing-export" / side
            if full_pipeline:
                scratch.mkdir(parents=True, exist_ok=True)
            prepare, command = job_for(
                bna,
                city,
                data_dir,
                options,
                full_pipeline=full_pipeline,
                scratch=scratch,
            )
            job = Job(
                prepare=prepare,
                command=command,
                cwd=pipeline.tree_of(bna),
                env=pipeline.environment(options),
                log=city_dir / "timing.log",
                export=city_dir
                / f"timing-{order.replace('-', '').lower()}-{side}.json",
            )
            seconds[side] = timer.time(job, runs)
        baseline = summarise(seconds["baseline"])
        candidate = summarise(seconds["candidate"])
        timings.append(
            OrderTiming(
                order=order,
                baseline=baseline,
                candidate=candidate,
                relative=candidate.mean / baseline.mean - 1,
            )
        )
    return tuple(timings)
