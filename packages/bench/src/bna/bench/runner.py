"""
Run both refs over the cities, compare their exports, and optionally time them.

``preflight`` checks everything that can be checked before any tree is created
(refs, ancestry, cities, work directory, database, ``uv``) and raises on the
first problem. ``execute`` then builds the trees, configures the database, and
runs, compares and times each city; a failing city is recorded and the next one
runs.
"""

import dataclasses
import datetime
import shutil
lazy import pathlib
lazy from collections.abc import Callable

from bna.bench import (
    cities,
    compare,
    database,
    pipeline,
    report,
    timing,
    trees,
    workdir,
)

CITIES_HINT = (
    "give one city as COUNTRY CITY [REGION] [FIPS_CODE], or a CSV file with "
    "--cities, such as integration/e2e-cities-XS.csv"
)


class UsageError(ValueError):
    """The command line is inconsistent, or a required tool is missing."""


# Every error `preflight` and `execute` raise to stop the run, with exit code 2.
BenchErrors = (
    UsageError,
    cities.CitiesError,
    database.DatabaseError,
    trees.TreeError,
    workdir.WorkDirError,
)


@dataclasses.dataclass(frozen=True)
class Request:
    """
    What ``bna-bench run`` was asked to do.

    Parameters:
        candidate: the candidate ref.
        baseline: the baseline ref.
        country: the country of the single city, if one is given.
        city: the single city.
        region: the single city's region.
        fips_code: the single city's FIPS code.
        cities_file: the CSV file of cities, if given.
        runs: the timed runs per tree and per order; 1 means no timing.
        full_pipeline: time import, compute and export instead of compute.
        tolerance: the numeric tolerance of the comparison.
        lodes_year: the year of the US job data.
        worldpop_year: the year of the WorldPop data.
        with_parts: the parts of the analysis to compute.
        db_cores: the cores to configure the database for.
        db_memory: the memory to configure the database for, in MB.
        work_dir: the work directory; the user cache folder when ``None``. A
            relative path is resolved against the current directory.
        database_url: the database URL.
    """

    candidate: str
    baseline: str = "main"
    country: str | None = None
    city: str | None = None
    region: str | None = None
    fips_code: str | None = None
    cities_file: pathlib.Path | None = None
    runs: int = 1
    full_pipeline: bool = False
    tolerance: float = 1e-9
    lodes_year: int | None = None
    worldpop_year: int | None = None
    with_parts: tuple[str, ...] = ()
    db_cores: int = 4
    db_memory: int = 4096
    work_dir: pathlib.Path | None = None
    database_url: str | None = None


@dataclasses.dataclass(frozen=True)
class Plan:
    """
    A request checked by ``preflight``, ready to run.

    Parameters:
        request: the request.
        repo: the repository's root.
        baseline: the baseline commit.
        candidate: the candidate commit.
        cities: the cities to compare.
        work_dir: the work directory.
        database_url: the reachable database's URL.
        timer: the timer, when the runs are timed.
    """

    request: Request
    repo: pathlib.Path
    baseline: trees.Commit
    candidate: trees.Commit
    cities: tuple[cities.City, ...]
    work_dir: pathlib.Path
    database_url: str
    timer: timing.HyperfineTimer | timing.PerfCounterTimer | None


def corpus(request: Request) -> tuple[cities.City, ...]:
    """
    Return the cities of a request: one from the command line, or a CSV file.

    Parameters:
        request: the request.

    Returns:
        The cities.

    Raises:
        UsageError: both or neither were given, or only a country.
        cities.CitiesError: the CSV file cannot be read.
    """
    given = request.country is not None or request.city is not None
    if given == (request.cities_file is not None):
        both = "both a city and --cities" if given else "no city"
        raise UsageError(f"{both} given: {CITIES_HINT}")
    if request.cities_file is not None:
        return tuple(cities.read_cities(request.cities_file))
    if request.country is None or request.city is None:
        raise UsageError(f"a city needs both COUNTRY and CITY: {CITIES_HINT}")
    return (
        cities.make_city(
            request.country, request.city, request.region, request.fips_code
        ),
    )


def preflight(request: Request, cwd: pathlib.Path | None = None) -> Plan:
    """
    Check a request before any tree is created.

    The checks run in order: both refs resolve, the baseline is an ancestor of
    the candidate, the cities, the work directory is outside the repository, the
    database is reachable, ``uv`` is installed; then the timer is chosen.

    Parameters:
        request: the request.
        cwd: a folder of the repository; the current directory by default.

    Returns:
        The plan.

    Raises:
        UsageError: the cities are given wrongly, or ``uv`` is missing.
        cities.CitiesError: the cities file cannot be read.
        database.DatabaseError: the database is not set or unreachable.
        trees.TreeError: a ref does not resolve, or is not on the baseline.
        workdir.WorkDirError: the work directory is inside the repository.
    """
    repo = trees.repo_root(cwd)
    baseline = trees.resolve(request.baseline, repo)
    candidate = trees.resolve(request.candidate, repo)
    trees.check_ancestor(baseline, candidate, repo)
    corpus_ = corpus(request)
    # Absolute, since every command runs from a tree or the repository.
    work_dir = (request.work_dir or workdir.default_work_dir()).expanduser().resolve()
    workdir.check_outside(work_dir, repo)
    database.check_reachable(request.database_url)
    if shutil.which("uv") is None:
        raise UsageError("uv is not installed: it builds each tree's environment")
    return Plan(
        request=request,
        repo=repo,
        baseline=baseline,
        candidate=candidate,
        cities=corpus_,
        work_dir=work_dir,
        database_url=request.database_url or "",
        timer=timing.select_timer() if request.runs > 1 else None,
    )


def run_city(
    plan: Plan,
    city: cities.City,
    bna: dict[str, pathlib.Path],
    run_dir: pathlib.Path,
    options: pipeline.AnalysisOptions,
) -> report.CityResult:
    """
    Prepare, analyse with both trees, compare, and time one city.

    Parameters:
        plan: the plan.
        city: the city.
        bna: the ``bna`` executable of the ``baseline`` and the ``candidate``.
        run_dir: the run's folder.
        options: the analysis options.

    Returns:
        The city's result; a failure is recorded, never raised.
    """
    city_dir = run_dir / city.slug
    data_dir = pipeline.shared_data_dir(plan.work_dir, options)
    log = city_dir / "prepare.log"
    code = pipeline.prepare(bna["baseline"], city, data_dir, options, log)
    if code != 0:
        return report.CityResult(
            city=city, failure=f"`bna prepare` failed (exit code {code}); see {log}"
        )
    for side in ("baseline", "candidate"):
        log = city_dir / f"{side}.log"
        code = pipeline.analyse(
            bna[side], city, data_dir, city_dir / side, options, log
        )
        if code != 0:
            return report.CityResult(
                city=city,
                failure=f"the {side} analysis failed (exit code {code}); see {log}",
            )
    comparison = compare.compare_folders(
        city_dir / "baseline", city_dir / "candidate", plan.request.tolerance
    )
    if not comparison.files:
        # An export that exits 0 but writes nothing must not read as SAME.
        return report.CityResult(
            city=city,
            failure=(
                "neither tree exported a CSV or GeoJSON file; see "
                f"{city_dir / 'baseline.log'} and {city_dir / 'candidate.log'}"
            ),
        )
    if plan.timer is None:
        return report.CityResult(city=city, comparison=comparison)
    try:
        timings = timing.time_city(
            bna,
            city,
            city_dir,
            data_dir,
            options,
            timer=plan.timer,
            runs=plan.request.runs,
            full_pipeline=plan.request.full_pipeline,
        )
    except timing.TimingError as e:
        return report.CityResult(
            city=city, comparison=comparison, timing_failure=str(e)
        )
    return report.CityResult(city=city, comparison=comparison, timings=timings)


def execute(plan: Plan, progress: Callable[[str], None]) -> report.RunReport:
    """
    Run a checked plan, and write its reports into the run's folder.

    Parameters:
        plan: the plan.
        progress: called with a short message as each step starts.

    Returns:
        The report.

    Raises:
        trees.TreeError: a tree cannot be created.
        database.DatabaseError: the database cannot be configured.
        workdir.WorkDirError: the run's folder cannot be created.
    """
    request = plan.request
    started = datetime.datetime.now(tz=datetime.UTC).replace(microsecond=0)
    run_dir = workdir.new_run_dir(plan.work_dir, plan.baseline, plan.candidate, started)
    progress(f"Run folder: {run_dir}")
    bna = {}
    for side, commit in (("baseline", plan.baseline), ("candidate", plan.candidate)):
        progress(f"Preparing the {side} tree: {commit.ref} ({commit.short})")
        bna[side] = trees.ensure_tree(
            commit, plan.work_dir, plan.repo, run_dir / "trees.log"
        )
    progress("Configuring the database")
    database.configure(plan.database_url, request.db_cores, request.db_memory)
    settings = database.settings_snapshot(plan.database_url)
    options = pipeline.AnalysisOptions(
        database_url=plan.database_url,
        lodes_year=request.lodes_year,
        worldpop_year=request.worldpop_year,
        with_parts=request.with_parts,
    )
    results = []
    for i, city in enumerate(plan.cities, start=1):
        progress(f"[{i}/{len(plan.cities)}] {city.label}")
        results.append(run_city(plan, city, bna, run_dir, options))
    value = report.RunReport(
        baseline=plan.baseline,
        candidate=plan.candidate,
        started=started.isoformat(),
        run_dir=str(run_dir),
        tolerance=request.tolerance,
        options={
            "runs": request.runs,
            "full_pipeline": request.full_pipeline,
            "lodes_year": request.lodes_year,
            "worldpop_year": request.worldpop_year,
            "with_parts": ",".join(request.with_parts) or None,
            "db_cores": request.db_cores,
            "db_memory": request.db_memory,
        },
        timer=plan.timer.name if plan.timer else None,
        settings=settings,
        warnings=(plan.timer.warning,) if plan.timer and plan.timer.warning else (),
        cities=tuple(results),
        inputs_dir=str(pipeline.shared_data_dir(plan.work_dir, options)),
    )
    (run_dir / "report.md").write_text(report.render_markdown(value), encoding="utf-8")
    (run_dir / "report.json").write_text(report.to_json(value), encoding="utf-8")
    return value
