"""Test the reports: exit codes, Markdown and JSON."""

import dataclasses
import json

import pytest

from bna.bench import report
from bna.bench.cities import City
from bna.bench.report import (
    CellExample,
    CityResult,
    CompareReport,
    FileComparison,
    FolderComparison,
    OrderTiming,
    RunReport,
    ScoreChange,
    Setting,
    Timing,
    Verdict,
)
from bna.bench.trees import Commit

SAME = FileComparison(name="mileage.csv", verdict=Verdict.SAME, rows=(4, 4))
DIFFERS = FileComparison(
    name="neighborhood_ways.geojson",
    verdict=Verdict.DIFFERS,
    rows=(1342, 1343),
    only_candidate=1,
    columns_only_candidate=("speed_limit_source",),
    changed_cells={"ft_seg_stress": 12},
    examples={
        "ft_seg_stress": CellExample(key=("road_id=365",), baseline=3, candidate=1)
    },
)
MISSING = FileComparison(
    name="neighborhood_census_blocks.geojson",
    verdict=Verdict.MISSING,
    rows=(142, 0),
    only_in="baseline",
)
ERROR = FileComparison(
    name="neighborhood_ways.geojson",
    verdict=Verdict.ERROR,
    error="neighborhood_ways.geojson: Expecting value: line 1 column 1",
)
SCORES = (ScoreChange(score_id="overall_score", baseline=18.51, candidate=36.81),)
CITY = City("united states", "santa rosa", "new mexico", "3570670")
TIMING = OrderTiming(
    order="A-B",
    baseline=Timing(mean=14.2, stdev=0.1, runs=3),
    candidate=Timing(mean=12.8, stdev=0.2, runs=3),
    relative=12.8 / 14.2 - 1,
)
SETTINGS = (
    Setting(name="work_mem", written="1GB", in_effect="4MB", status="not applied"),
    Setting(name="shared_buffers", written="1GB", in_effect="1GB", status="applied"),
)


def compare_report(*files: FileComparison, scores: tuple | None = ()) -> CompareReport:
    """Build a compare report."""
    return CompareReport(
        baseline="a",
        candidate="b",
        tolerance=1e-9,
        result=FolderComparison(
            files=files, not_compared=("neighborhood_ways.shp",), scores=scores
        ),
    )


def run_report(*cities: CityResult, timer: str | None = "hyperfine") -> RunReport:
    """Build a run report."""
    return RunReport(
        baseline=Commit("main", "c60acd2a5e0f"),
        candidate=Commit("feature/x", "ba38cdb11111"),
        started="2026-12-05T10:00:00+00:00",
        run_dir="/cache/bna-bench/runs/20261205T100000",
        tolerance=1e-9,
        options={"runs": 3, "full_pipeline": False, "lodes_year": None},
        timer=timer,
        settings=SETTINGS,
        warnings=("hyperfine is not installed",),
        cities=cities,
    )


def city(*files: FileComparison, **kwargs: object) -> CityResult:
    """Build a city result."""
    return CityResult(
        city=CITY,
        comparison=FolderComparison(files=files, scores=()),
        **kwargs,  # ty: ignore[invalid-argument-type]
    )


ALL_REPORTS = [
    compare_report(SAME),
    compare_report(SAME, DIFFERS, scores=SCORES),
    compare_report(SAME, MISSING, scores=None),
    compare_report(SAME, ERROR),
    run_report(city(SAME), timer=None),
    run_report(city(SAME, DIFFERS), CityResult(city=CITY, failure="import failed")),
    run_report(city(SAME, DIFFERS, timings=(TIMING,))),
    run_report(city(SAME, timings=(TIMING,))),
    run_report(city(SAME, timing_failure="hyperfine failed, see timing.log")),
]


@pytest.mark.parametrize(
    ("value", "code"),
    [
        (compare_report(SAME), 0),
        (compare_report(), 0),
        (compare_report(SAME, DIFFERS), 1),
        (compare_report(SAME, MISSING), 1),
        (compare_report(DIFFERS, ERROR), 2),
        (run_report(city(SAME)), 0),
        (run_report(city(SAME), city(DIFFERS)), 1),
        (run_report(city(SAME), CityResult(city=CITY, failure="import failed")), 2),
        (run_report(city(DIFFERS), CityResult(city=CITY, failure="failed")), 2),
        (run_report(city(SAME, timing_failure="hyperfine failed")), 2),
        (run_report(city(ERROR)), 2),
    ],
)
def test_exit_code(value: CompareReport | RunReport, code: int) -> None:
    """Ensure each case maps to its exit code (Correctness Property 6)."""
    assert report.exit_code(value) == code


@pytest.mark.parametrize("value", ALL_REPORTS)
def test_no_change_statement_iff_exit_code_zero(
    value: CompareReport | RunReport,
) -> None:
    """Ensure the 'no result changed' statement appears only on exit code 0."""
    markdown = report.render_markdown(value)
    assert (report.NO_CHANGE in markdown) == (report.exit_code(value) == 0)


@pytest.mark.parametrize("value", ALL_REPORTS)
def test_no_timing_verdict(value: CompareReport | RunReport) -> None:
    """Ensure no rendering judges a timing (Correctness Property 10)."""
    for text in (report.render_markdown(value), report.to_json(value)):
        lowered = text.lower()
        for word in ("faster", "slower", "significant"):
            assert word not in lowered


@pytest.mark.parametrize("value", ALL_REPORTS)
def test_json_round_trips_with_the_markdown_content(
    value: CompareReport | RunReport,
) -> None:
    """Ensure the JSON parses and holds what the Markdown shows."""
    document = json.loads(report.to_json(value))
    assert document["exit_code"] == report.exit_code(value)
    markdown = report.render_markdown(value)
    files = report.file_comparisons(value)
    json_files = (
        document["result"]["files"]
        if isinstance(value, CompareReport)
        else [
            f
            for c in document["cities"]
            if c["comparison"] is not None
            for f in c["comparison"]["files"]
        ]
    )
    assert [f["name"] for f in json_files] == [f.name for f in files]
    assert [f["verdict"] for f in json_files] == [str(f.verdict) for f in files]
    for f in json_files:
        if f["verdict"] == "SAME":
            assert f"`{f['name']}` ({f['rows'][0]})" in markdown
        else:
            assert f"`{f['name']}`: {f['verdict']}" in markdown
        for column, count in f["changed_cells"].items():
            assert f"| `{column}` | {count} |" in markdown


def test_compare_markdown_shows_changes_examples_and_scores() -> None:
    """Ensure rows, one-sided columns, examples, scores and skipped files show."""
    markdown = report.render_markdown(compare_report(SAME, DIFFERS, scores=SCORES))
    assert "❗ **1 of 2 files differs**, 1 `SAME`." in markdown
    assert "### `neighborhood_ways.geojson`: DIFFERS" in markdown
    assert (
        "1342 rows in the baseline, 1343 in the candidate; "
        "0 only in the baseline, 1 only in the candidate."
    ) in markdown
    assert "Columns only in the candidate: `speed_limit_source`." in markdown
    assert "| `ft_seg_stress` | 12 | `road_id=365` | 3 | 1 |" in markdown
    assert "| `overall_score` | 18.51 | 36.81 | +18.3 |" in markdown
    assert "**SAME** (1 file, rows per side): `mileage.csv` (4)." in markdown
    assert (
        "Not compared: the Shapefile of `neighborhood_ways`, which duplicates its "
        "GeoJSON layer."
    ) in markdown
    assert markdown.index("## Scores") < markdown.index("## Files")


def test_compare_markdown_missing_error_and_unchanged_scores() -> None:
    """Ensure MISSING names its side, ERROR its reason, and scores their state."""
    markdown = report.render_markdown(compare_report(MISSING, ERROR, scores=None))
    assert "💥 **1 of 2 files differs**, **1 could not be compared**" in markdown
    assert "Only in the baseline, with 142 rows." in markdown
    assert "Could not be compared: neighborhood_ways.geojson: Expecting" in markdown
    assert "Not compared: no `neighborhood_overall_scores.csv`" in markdown
    same = report.render_markdown(compare_report(SAME))
    assert "All 1 compared file are `SAME`. The scores are unchanged." in same
    assert "## Scores" not in same


def test_unkeyed_file_says_why_it_has_no_columns() -> None:
    """Ensure a multiset comparison explains why no column is broken down."""
    unkeyed = FileComparison(
        name="unknown.csv",
        verdict=Verdict.DIFFERS,
        rows=(2, 2),
        only_baseline=1,
        only_candidate=1,
        unkeyed="the file has no natural key",
    )
    markdown = report.render_markdown(compare_report(unkeyed))
    assert (
        "Compared as a multiset (the file has no natural key): rows are matched "
        "whole, so the changes are not broken down by column."
    ) in markdown
    assert "| Column |" not in markdown
    assert "multiset" not in report.render_markdown(compare_report(DIFFERS))


def test_example_key_is_never_shortened() -> None:
    """Ensure a long key stays whole, while a long value is shortened."""
    key = ("source_blockid20=350199616001194", "target_blockid20=350199616003031")
    differs = dataclasses.replace(
        DIFFERS,
        changed_cells={"low_stress_cost": 1},
        examples={
            "low_stress_cost": CellExample(key=key, baseline="", candidate="x" * 99)
        },
    )
    markdown = report.render_markdown(compare_report(differs))
    assert f"`{', '.join(key)}` | (empty) | {'x' * 59}… |" in markdown


def test_run_markdown_shows_refs_cities_settings_and_timings() -> None:
    """Ensure a run report shows everything Requirement 3, 8 and 9 ask for."""
    value = run_report(
        city(SAME, DIFFERS, timings=(TIMING,)),
        CityResult(city=CITY, failure="import failed, see import.log"),
    )
    markdown = report.render_markdown(value)
    assert markdown.startswith("# bna-bench: `feature/x` (ba38cdb) vs `main` (c60acd2)")
    assert "💥 **1 of 2 cities differs**, **1 failed**, 0 `SAME`." in markdown
    assert "⚠️ hyperfine is not installed" in markdown
    assert "| santa rosa, new mexico | ❗ DIFFERS | unchanged | 1 | -9.9% |" in markdown
    assert "| santa rosa, new mexico | 💥 FAILED | — | — | — |" in markdown
    assert "## ❗ santa rosa, new mexico, united states: DIFFERS" in markdown
    assert "## 💥 santa rosa, new mexico, united states: FAILED" in markdown
    assert "import failed, see import.log" in markdown
    assert "hyperfine, compute stage, 3 runs after 1 warm-up" in markdown
    assert "| 14.20 ± 0.10 s | 12.80 ± 0.20 s | -9.9% |" in markdown
    assert "- **Baseline**: `main` at `c60acd2a5e0f`" in markdown
    assert "- **Started**: 2026-12-05 10:00 UTC" in markdown
    assert "- **Options**: 3 timed runs per ref and order" in markdown
    assert "lodes_year" not in markdown
    assert (
        "⚠️ 1 setting written by `bna configure` is not in effect, so the timings "
        "do not reflect a tuned database:"
    ) in markdown
    assert "| work_mem | 1GB | 4MB | ⚠️ not applied |" in markdown
    assert "| shared_buffers | 1GB | 1GB | applied |" in markdown


def test_run_headline_counts_the_cities() -> None:
    """Ensure the headline counts SAME and DIFFERS cities (Requirement 8.3)."""
    same = report.render_markdown(run_report(city(SAME), city(SAME)))
    assert f"✅ {report.NO_CHANGE} 2 of 2 cities `SAME`." in same
    differs = report.render_markdown(run_report(city(SAME), city(DIFFERS)))
    assert "❗ **1 of 2 cities differs**, 1 `SAME`." in differs


def test_run_markdown_names_the_shared_inputs() -> None:
    """Ensure the run details give the inputs folder when there is one."""
    value = dataclasses.replace(run_report(city(SAME)), inputs_dir="/w/inputs/default")
    markdown = report.render_markdown(value)
    assert "- **Inputs**: `/w/inputs/default` (reused by later runs)" in markdown
    assert "**Inputs**" not in report.render_markdown(run_report(city(SAME)))


def test_run_markdown_sections_in_order() -> None:
    """Ensure changed cities come first, and the database settings last."""
    same_city = CityResult(
        city=City("spain", "valencia"),
        comparison=FolderComparison(files=(SAME,), scores=()),
    )
    value = run_report(same_city, city(SAME, DIFFERS, timings=(TIMING,)))
    markdown = report.render_markdown(value)
    order = [
        "| City | Result |",
        "## ❗ santa rosa",
        "## ✅ valencia, spain: SAME",
        "## Timing",
        "## Run details",
        "## Database settings",
    ]
    positions = [markdown.index(heading) for heading in order]
    assert positions == sorted(positions)
    assert markdown.rstrip().endswith("| shared_buffers | 1GB | 1GB | applied |")


def test_run_markdown_without_timer_or_settings() -> None:
    """Ensure untimed runs have no timing section, and unread settings warn."""
    value = dataclasses.replace(
        run_report(city(SAME), timer=None), settings=None, warnings=()
    )
    markdown = report.render_markdown(value)
    assert "## Timing" not in markdown
    assert "Candidate vs baseline" not in markdown
    assert "could not be read" in markdown


def test_all_settings_applied() -> None:
    """Ensure applied settings get no warning, and no timing caveat."""
    applied = (SETTINGS[1],)
    value = dataclasses.replace(run_report(city(SAME), timer=None), settings=applied)
    markdown = report.render_markdown(value)
    assert "All 1 setting written by `bna configure` are in effect:" in markdown
    assert "⚠️ 1 setting" not in markdown


def test_timing_failure_is_reported() -> None:
    """Ensure a failed timing is shown with its reason, and in the overview."""
    value = run_report(city(SAME, timing_failure="hyperfine failed, see timing.log"))
    markdown = report.render_markdown(value)
    assert "timing failed: hyperfine failed, see timing.log" in markdown
    assert "💥 no city differs, **timing failed for 1 city**, 1 `SAME`." in markdown
    assert "| ✅ SAME | unchanged | 0 | failed |" in markdown
