"""Test the timers (``process.run`` mocked)."""

from __future__ import annotations

import dataclasses
import pathlib
import shlex
import shutil
from typing import TYPE_CHECKING

import pytest

from bna.bench import (
    pipeline,
    process,
    report,
    timing,
)
from bna.bench.cities import make_city

if TYPE_CHECKING:
    from collections.abc import (
        Mapping,
        Sequence,
    )

    from pytest_mock import MockerFixture

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "hyperfine-2.0.json"
CITY = make_city("united states", "santa rosa", "new mexico", "3570670")
URL = "postgresql://postgres:postgres@localhost:5432/postgres"


@dataclasses.dataclass
class Recorder:
    """The commands given to ``process.run``, with their tree."""

    calls: list[tuple[str, Sequence[str] | str]] = dataclasses.field(
        default_factory=list
    )
    fail_on: str | None = None


@pytest.fixture
def recorder(mocker: MockerFixture) -> Recorder:
    """
    Record ``process.run``; hyperfine calls write the fixture as their export.

    A command containing ``fail_on`` exits with 1.
    """
    state = Recorder()

    def fake_run(
        args: Sequence[str] | str,
        *,
        cwd: pathlib.Path,
        log: pathlib.Path | None,  # noqa: ARG001
        env: Mapping[str, str],
    ) -> int:
        assert env["DATABASE_URL"] == URL
        state.calls.append((cwd.name, args))
        text = args if isinstance(args, str) else shlex.join(args)
        if state.fail_on and state.fail_on in text:
            return 1
        if not isinstance(args, str) and args[0] == timing.HYPERFINE:
            export = pathlib.Path(args[args.index("--export-json") + 1])
            shutil.copy(FIXTURE, export)
        return 0

    mocker.patch.object(process, "run", side_effect=fake_run)
    return state


def trees(tmp_path: pathlib.Path) -> dict[str, pathlib.Path]:
    """Return the bna executables of both trees."""
    return {
        side: tmp_path / "trees" / side / ".venv" / "bin" / "bna"
        for side in ("baseline", "candidate")
    }


def options(tmp_path: pathlib.Path) -> pipeline.AnalysisOptions:
    """Build the analysis options."""
    del tmp_path
    return pipeline.AnalysisOptions(database_url=URL)


def time_city(
    tmp_path: pathlib.Path,
    timer: timing.HyperfineTimer | timing.PerfCounterTimer,
    *,
    runs: int = 3,
    full_pipeline: bool = False,
) -> tuple[report.OrderTiming, ...]:
    """Time both trees on Santa Rosa."""
    return timing.time_city(
        trees(tmp_path),
        CITY,
        tmp_path / "run" / CITY.slug,
        tmp_path / "inputs" / "default",
        options(tmp_path),
        timer=timer,
        runs=runs,
        full_pipeline=full_pipeline,
    )


def test_summarise() -> None:
    """Ensure the mean, the sample deviation and the count."""
    two = timing.summarise([2.0, 4.0])
    assert (two.mean, two.runs) == (3.0, 2)
    assert two.stdev == pytest.approx(2**0.5)
    assert timing.summarise([5.0]) == report.Timing(mean=5.0, stdev=0.0, runs=1)


def test_read_hyperfine_fixture() -> None:
    """Ensure the wall-clock times are read from hyperfine 2.0's layout."""
    assert timing.read_hyperfine(FIXTURE) == [14.21, 14.35, 14.08]


def test_read_hyperfine_other_layout(tmp_path: pathlib.Path) -> None:
    """Ensure an unexpected layout is a TimingError naming the file."""
    export = tmp_path / "old.json"
    export.write_text('{"results": [{"times": [1.0]}]}')
    with pytest.raises(timing.TimingError, match=r"old\.json"):
        timing.read_hyperfine(export)


def test_select_timer(mocker: MockerFixture) -> None:
    """Ensure hyperfine is chosen when installed, with a warning otherwise."""
    which = mocker.patch.object(shutil, "which", return_value="/usr/bin/hyperfine")
    chosen = timing.select_timer()
    assert chosen.name == "hyperfine"
    assert chosen.warning is None
    which.return_value = None
    chosen = timing.select_timer()
    assert chosen.name == "built-in (time.perf_counter)"
    assert chosen.warning == timing.HYPERFINE_MISSING


def test_perf_counter_protocol(tmp_path: pathlib.Path, recorder: Recorder) -> None:
    """Ensure preparation, warm-up and timed runs, in both orders."""
    timings = time_city(tmp_path, timing.PerfCounterTimer(), runs=2)
    bna = {side: str(path) for side, path in trees(tmp_path).items()}
    data = str(tmp_path / "inputs" / "default" / CITY.slug)
    positional = ["united states", "santa rosa", "new mexico"]

    def per_tree(side: str) -> list[tuple[str, Sequence[str] | str]]:
        imports = [bna[side], "import", "all", "--data-dir", data, *positional]
        prepare = shlex.join([bna[side], "configure", "reset"]) + " && "
        prepare += shlex.join([*imports, "3570670"])
        compute = [bna[side], "compute", "--data-dir", data, *positional]
        return [(side, prepare), (side, compute)] * 3

    assert recorder.calls == [
        *per_tree("baseline"),
        *per_tree("candidate"),
        *per_tree("candidate"),
        *per_tree("baseline"),
    ]
    assert [t.order for t in timings] == ["A-B", "B-A"]
    assert all(t.baseline.runs == t.candidate.runs == 2 for t in timings)


def test_hyperfine_follows_the_same_protocol(
    tmp_path: pathlib.Path, recorder: Recorder
) -> None:
    """Ensure hyperfine gets the same preparation and command (Property 11)."""
    timings = time_city(tmp_path, timing.HyperfineTimer(), runs=3)
    assert [side for side, _ in recorder.calls] == [
        "baseline",
        "candidate",
        "candidate",
        "baseline",
    ]
    for _, args in recorder.calls:
        assert isinstance(args, list)
        assert args[:7] == [
            "hyperfine",
            "-N",
            "--warmup",
            "1",
            "--runs",
            "3",
            "--show-output",
        ]
        prepare = args[args.index("--prepare") + 1]
        command = shlex.split(args[-1])
        assert prepare.endswith("3570670")
        assert "configure reset && " in prepare
        assert command[1:3] == ["compute", "--data-dir"]
    exports = sorted(p.name for p in (tmp_path / "run" / CITY.slug).glob("*.json"))
    assert exports == [
        "timing-ab-baseline.json",
        "timing-ab-candidate.json",
        "timing-ba-baseline.json",
        "timing-ba-candidate.json",
    ]
    [ab, ba] = timings
    assert ab.baseline.runs == 3
    assert ab.relative == pytest.approx(0.0)
    assert ba.order == "B-A"


def test_both_timers_prepare_and_time_the_same_commands(
    tmp_path: pathlib.Path, recorder: Recorder
) -> None:
    """Ensure the built-in timer runs what hyperfine is given."""
    time_city(tmp_path, timing.HyperfineTimer(), runs=2)
    hyperfine = [
        (side, args[args.index("--prepare") + 1], shlex.split(args[-1]))
        for side, args in recorder.calls
        if isinstance(args, list)
    ]
    recorder.calls.clear()
    time_city(tmp_path, timing.PerfCounterTimer(), runs=2)
    builtin = [
        (side, prepare, command)
        for (side, prepare), (_, command) in zip(
            recorder.calls[::2], recorder.calls[1::2], strict=True
        )
    ]
    # The built-in timer repeats each (preparation, command) pair: once for the
    # warm-up, then once per run.
    assert builtin[::3] == hyperfine
    assert len(builtin) == len(hyperfine) * 3


def test_full_pipeline_commands(tmp_path: pathlib.Path) -> None:
    """Ensure the full pipeline times import, compute and export."""
    bna = trees(tmp_path)["baseline"]
    scratch = tmp_path / "scratch"
    prepare, command = timing.job_for(
        bna,
        CITY,
        tmp_path / "data",
        options(tmp_path),
        full_pipeline=True,
        scratch=scratch,
    )
    assert prepare == f"{bna} configure reset"
    assert isinstance(command, str)
    stages = command.split(" && ")
    assert [shlex.split(s)[1] for s in stages] == ["import", "compute", "export"]
    assert stages[2].endswith(f"local-custom {scratch}")
    hyperfine = timing.HyperfineTimer().arguments(
        timing.Job(
            prepare=prepare,
            command=command,
            cwd=tmp_path,
            env={},
            log=tmp_path / "x.log",
            export=tmp_path / "x.json",
        ),
        2,
    )
    assert hyperfine[1] == "-S"
    assert hyperfine[-1] == command


@pytest.mark.parametrize(
    "timer", [timing.HyperfineTimer(), timing.PerfCounterTimer()], ids=lambda t: t.name
)
def test_failing_timed_run(
    tmp_path: pathlib.Path,
    recorder: Recorder,
    timer: timing.HyperfineTimer | timing.PerfCounterTimer,
) -> None:
    """Ensure a failing run is a TimingError pointing at the log."""
    recorder.fail_on = "compute"
    with pytest.raises(timing.TimingError, match=r"timing\.log"):
        time_city(tmp_path, timer)
