"""Test the analysis chain run in each tree (``process.run`` mocked)."""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

import pytest

from bna.bench import (
    pipeline,
    process,
)
from bna.bench.cities import (
    City,
    make_city,
)

if TYPE_CHECKING:
    import pathlib
    from collections.abc import (
        Mapping,
        Sequence,
    )

    from pytest_mock import MockerFixture

US = make_city("united states", "santa rosa", "new mexico", "3570670")
NON_US = make_city("spain", "valencia")
ACCENTS = make_city("united states", "cañon city", "colorado", "0811810")
URL = "postgresql://postgres:postgres@localhost:5432/postgres"


@dataclasses.dataclass(frozen=True)
class Call:
    """One recorded call of ``process.run``."""

    args: list[str]
    cwd: pathlib.Path
    log: pathlib.Path | None
    env: Mapping[str, str]


@dataclasses.dataclass
class Recorder:
    """The recorded calls of ``process.run``, and the stage made to fail."""

    calls: list[Call] = dataclasses.field(default_factory=list)
    fail_on: list[str] | None = None


@pytest.fixture
def recorder(mocker: MockerFixture) -> Recorder:
    """Record the calls of ``process.run``; ``fail_on`` makes a stage exit 7."""
    state = Recorder()

    def fake_run(
        args: Sequence[str] | str,
        *,
        cwd: pathlib.Path,
        log: pathlib.Path | None,
        env: Mapping[str, str],
    ) -> int:
        assert isinstance(args, list)
        state.calls.append(Call(args=list(args), cwd=cwd, log=log, env=env))
        return 7 if args[2:4] == state.fail_on else 0

    mocker.patch.object(process, "run", side_effect=fake_run)
    return state


def bna_of(tmp_path: pathlib.Path, name: str) -> pathlib.Path:
    """Return the ``bna`` executable of a tree."""
    return tmp_path / "trees" / name / ".venv" / "bin" / "bna"


def options(tmp_path: pathlib.Path, **kwargs: object) -> pipeline.AnalysisOptions:
    """Build analysis options."""
    del tmp_path
    return pipeline.AnalysisOptions(
        database_url=URL,
        **kwargs,  # ty: ignore[invalid-argument-type]
    )


def analyse(
    tmp_path: pathlib.Path, name: str, city: City, opts: pipeline.AnalysisOptions
) -> int:
    """Analyse a city with a tree, into the run's folder."""
    city_dir = tmp_path / "run" / city.slug
    return pipeline.analyse(
        bna_of(tmp_path, name),
        city,
        city_dir / "data",
        city_dir / name,
        opts,
        city_dir / f"{name}.log",
    )


def test_prepare_us_city(tmp_path: pathlib.Path, recorder: Recorder) -> None:
    """Ensure prepare runs in the tree, into the shared inputs, with bna's cache."""
    opts = options(tmp_path, lodes_year=2022, worldpop_year=2020)
    data_dir = pipeline.shared_data_dir(tmp_path / "work", opts)
    assert data_dir == tmp_path / "work" / "inputs" / "lodes-2022_worldpop-2020"
    log = tmp_path / "prepare.log"
    assert pipeline.prepare(bna_of(tmp_path, "base"), US, data_dir, opts, log) == 0
    [call] = recorder.calls
    assert call.args[1:] == [
        "-vv",
        "prepare",
        "--data-dir",
        str(data_dir),
        "--lodes-year",
        "2022",
        "--worldpop-year",
        "2020",
        "united states",
        "santa rosa",
        "new mexico",
        "3570670",
    ]
    assert call.cwd == tmp_path / "trees" / "base"
    assert call.log == log


def test_shared_data_dir_by_input_years(tmp_path: pathlib.Path) -> None:
    """Ensure runs with the same years share inputs, and other years do not."""
    work_dir = tmp_path / "work"
    default = pipeline.shared_data_dir(work_dir, options(tmp_path))
    parts = options(tmp_path, with_parts=("features",))
    assert pipeline.shared_data_dir(work_dir, parts) == default
    assert default == work_dir / "inputs" / "default"
    assert pipeline.shared_data_dir(
        work_dir, options(tmp_path, worldpop_year=2020)
    ) == (work_dir / "inputs" / "worldpop-2020")


def test_usa_reads_the_folder_prepare_fills(
    tmp_path: pathlib.Path, recorder: Recorder
) -> None:
    """Ensure ``usa`` reads the ``united-states`` folder that prepare writes."""
    city = make_city("usa", "santa rosa", "new mexico", "3570670")
    assert city == US
    analyse(tmp_path, "base", city, options(tmp_path))
    imports = recorder.calls[1].args
    assert imports[5].endswith("/santa-rosa-new-mexico-united-states")
    assert imports[6] == "united states"


@pytest.mark.parametrize(
    ("city", "positional"),
    [
        (US, ["united states", "santa rosa", "new mexico", "3570670"]),
        (NON_US, ["spain", "valencia", "spain", "0000000"]),
        (ACCENTS, ["united states", "cañon city", "colorado", "0811810"]),
    ],
)
def test_analyse_commands(
    tmp_path: pathlib.Path, recorder: Recorder, city: City, positional: list[str]
) -> None:
    """Ensure the four stages, in order, for US, non-US and accented cities."""
    assert analyse(tmp_path, "base", city, options(tmp_path)) == 0
    bna = str(bna_of(tmp_path, "base"))
    inputs = str(tmp_path / "run" / city.slug / "data" / city.slug)
    export_dir = tmp_path / "run" / city.slug / "base"
    assert [c.args for c in recorder.calls] == [
        [bna, "-vv", "configure", "reset"],
        [bna, "-vv", "import", "all", "--data-dir", inputs, *positional],
        [bna, "-vv", "compute", "--data-dir", inputs, *positional[:3]],
        [bna, "-vv", "export", "local-custom", str(export_dir)],
    ]
    assert export_dir.is_dir()
    for call in recorder.calls:
        assert call.cwd == tmp_path / "trees" / "base"
        assert call.env["DATABASE_URL"] == URL
        assert "VIRTUAL_ENV" not in call.env
        assert call.log == tmp_path / "run" / city.slug / "base.log"


def test_options_reach_the_right_stages(
    tmp_path: pathlib.Path, recorder: Recorder
) -> None:
    """Ensure the LODES year goes to import, and the parts to compute only."""
    opts = options(tmp_path, lodes_year=2019, with_parts=("features", "stress"))
    analyse(tmp_path, "base", US, opts)
    by_stage = {c.args[2]: c.args for c in recorder.calls}
    assert by_stage["import"][6:8] == ["--lodes-year", "2019"]
    assert by_stage["compute"][5:9] == [
        "--with-parts",
        "features",
        "--with-parts",
        "stress",
    ]
    for stage in ("configure", "import", "export"):
        assert "--with-parts" not in by_stage[stage]


def test_both_trees_get_the_same_inputs_and_options(
    tmp_path: pathlib.Path, recorder: Recorder
) -> None:
    """Ensure both trees read one data folder (Correctness Property 8)."""
    opts = options(tmp_path, lodes_year=2019, with_parts=("connectivity",))
    analyse(tmp_path, "base", US, opts)
    analyse(tmp_path, "cand", US, opts)
    base, cand = recorder.calls[:4], recorder.calls[4:]

    def without_tree(call: Call) -> list[str]:
        return call.args[1:]

    assert [without_tree(c) for c in base[:3]] == [without_tree(c) for c in cand[:3]]
    assert base[3].args[-1] != cand[3].args[-1]
    assert {c.cwd.name for c in base} == {"base"}
    assert {c.cwd.name for c in cand} == {"cand"}


@pytest.mark.parametrize(
    ("failing", "stages_run"),
    [
        (["configure", "reset"], 1),
        (["import", "all"], 2),
        (["compute", "--data-dir"], 3),
        (["export", "local-custom"], 4),
    ],
)
def test_analyse_stops_at_the_first_failure(
    tmp_path: pathlib.Path, recorder: Recorder, failing: list[str], stages_run: int
) -> None:
    """Ensure a failing stage stops the chain and its exit code is returned."""
    recorder.fail_on = failing
    assert analyse(tmp_path, "base", US, options(tmp_path)) == 7
    assert len(recorder.calls) == stages_run
