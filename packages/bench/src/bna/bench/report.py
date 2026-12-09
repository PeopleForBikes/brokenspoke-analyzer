"""
Define the bench reports, and render them as Markdown and JSON.

The same data model serves both commands: a ``CompareReport`` for
``bna-bench compare`` and a ``RunReport`` for ``bna-bench run``.
"""

import dataclasses
import datetime
import enum
import json
import pathlib
lazy from collections.abc import Mapping

from bna.bench import rules
lazy from bna.bench.cities import City
lazy from bna.bench.trees import Commit


class Verdict(enum.StrEnum):
    """Verdict on one compared file."""

    SAME = "SAME"
    DIFFERS = "DIFFERS"
    MISSING = "MISSING"
    ERROR = "ERROR"


@dataclasses.dataclass(frozen=True)
class CellExample:
    """
    One changed cell, given as an example of a column's changes.

    Parameters:
        key: the row's key, as ``column=value`` strings.
        baseline: the value in the baseline.
        candidate: the value in the candidate.
    """

    key: tuple[str, ...]
    baseline: object
    candidate: object


@dataclasses.dataclass(frozen=True)
class FileComparison:
    """
    Result of the comparison of one file.

    Parameters:
        name: the file name.
        verdict: the verdict.
        rows: the number of rows in the baseline and in the candidate.
        only_baseline: rows found only in the baseline.
        only_candidate: rows found only in the candidate.
        columns_only_baseline: columns found only in the baseline.
        columns_only_candidate: columns found only in the candidate.
        changed_cells: number of changed cells per column.
        examples: one changed cell per column.
        only_in: for a ``MISSING`` file, the side that has it.
        error: for an ``ERROR`` file, why it could not be compared.
        unkeyed: why the rows were compared as multisets, without a key; then
            no change is broken down by column.
    """

    name: str
    verdict: Verdict
    rows: tuple[int, int] = (0, 0)
    only_baseline: int = 0
    only_candidate: int = 0
    columns_only_baseline: tuple[str, ...] = ()
    columns_only_candidate: tuple[str, ...] = ()
    changed_cells: Mapping[str, int] = dataclasses.field(default_factory=dict)
    examples: Mapping[str, CellExample] = dataclasses.field(default_factory=dict)
    only_in: str | None = None
    error: str | None = None
    unkeyed: str | None = None


@dataclasses.dataclass(frozen=True)
class ScoreChange:
    """
    A score whose normalized value changed.

    Parameters:
        score_id: the score's identifier.
        baseline: the baseline value, or ``None`` if the score is missing there.
        candidate: the candidate value, or ``None`` if the score is missing there.
    """

    score_id: str
    baseline: object
    candidate: object


@dataclasses.dataclass(frozen=True)
class FolderComparison:
    """
    Result of the comparison of two export folders.

    Parameters:
        files: the compared files, by name.
        not_compared: files of either folder that are not CSV or GeoJSON.
        scores: the changed scores; empty if none changed; ``None`` if either
            folder has no scores file.
    """

    files: tuple[FileComparison, ...]
    not_compared: tuple[str, ...] = ()
    scores: tuple[ScoreChange, ...] | None = None


@dataclasses.dataclass(frozen=True)
class CompareReport:
    """
    Report of ``bna-bench compare``.

    Parameters:
        baseline: the baseline export folder.
        candidate: the candidate export folder.
        tolerance: the numeric tolerance used.
        result: the comparison.
    """

    baseline: str
    candidate: str
    tolerance: float
    result: FolderComparison


@dataclasses.dataclass(frozen=True)
class Timing:
    """
    Wall-clock timing of one tree.

    Parameters:
        mean: mean wall-clock time, in seconds.
        stdev: sample standard deviation, in seconds.
        runs: number of timed runs.
    """

    mean: float
    stdev: float
    runs: int


@dataclasses.dataclass(frozen=True)
class OrderTiming:
    """
    Timings of both trees in one order.

    Parameters:
        order: ``A-B`` (baseline first) or ``B-A`` (candidate first).
        baseline: the baseline's timing.
        candidate: the candidate's timing.
        relative: ``candidate.mean / baseline.mean - 1``.
    """

    order: str
    baseline: Timing
    candidate: Timing
    relative: float


@dataclasses.dataclass(frozen=True)
class Setting:
    """
    A database setting written by ``bna configure``, and its value in effect.

    Parameters:
        name: the setting's name.
        written: the value written to ``postgresql.auto.conf``.
        in_effect: the value in effect, with its unit.
        status: ``applied``, ``not applied`` or ``waiting for a restart``.
    """

    name: str
    written: str
    in_effect: str
    status: str


@dataclasses.dataclass(frozen=True)
class CityResult:
    """
    Result of one city in a run.

    Parameters:
        city: the city.
        comparison: the comparison of both exports, unless the city failed.
        failure: why the city failed, with the path of its log.
        timings: the timings, when the runs were timed.
        timing_failure: why the timing failed, with the path of its log.
    """

    city: City
    comparison: FolderComparison | None = None
    failure: str | None = None
    timings: tuple[OrderTiming, ...] = ()
    timing_failure: str | None = None


@dataclasses.dataclass(frozen=True)
class RunReport:
    """
    Report of ``bna-bench run``.

    Parameters:
        baseline: the baseline ref and commit.
        candidate: the candidate ref and commit.
        started: when the run started, in ISO 8601.
        run_dir: the folder holding the run's exports, logs and reports.
        tolerance: the numeric tolerance used.
        options: the options shared by both trees and the timing options.
        timer: the timer used, or ``None`` when the runs were not timed.
        settings: the database settings, or ``None`` if they could not be read.
        warnings: warnings to show.
        cities: the result of each city.
        inputs_dir: the data folder of the prepared inputs, shared by runs.
    """

    baseline: Commit
    candidate: Commit
    started: str
    run_dir: str
    tolerance: float
    options: Mapping[str, object]
    timer: str | None
    settings: tuple[Setting, ...] | None
    warnings: tuple[str, ...]
    cities: tuple[CityResult, ...]
    inputs_dir: str = ""


# Statement made when, and only when, the exit code is 0 (Requirement 3.5).
NO_CHANGE = "The candidate changed no result in the compared files."

# Longest value shown in a Markdown table cell; the JSON report keeps it whole.
MAX_VALUE_LENGTH = 60


def file_comparisons(report: CompareReport | RunReport) -> list[FileComparison]:
    """
    List every file comparison of a report.

    Parameters:
        report: the report.

    Returns:
        The file comparisons, of every city for a run.
    """
    if isinstance(report, CompareReport):
        return list(report.result.files)
    return [
        f
        for city in report.cities
        if city.comparison is not None
        for f in city.comparison.files
    ]


def exit_code(report: CompareReport | RunReport) -> int:
    """
    Return the exit code a report calls for.

    Parameters:
        report: the report.

    Returns:
        2 if an error or a failure prevented a complete comparison, otherwise 1
        if a file differs or is missing, otherwise 0.
    """
    files = file_comparisons(report)
    failed = isinstance(report, RunReport) and any(
        city.failure or city.timing_failure for city in report.cities
    )
    if failed or any(f.verdict == Verdict.ERROR for f in files):
        return 2
    if any(f.verdict in {Verdict.DIFFERS, Verdict.MISSING} for f in files):
        return 1
    return 0


def to_json(report: CompareReport | RunReport) -> str:
    """
    Serialise a report as JSON.

    Parameters:
        report: the report.

    Returns:
        The report as an indented JSON document, with its exit code.
    """
    document = {"exit_code": exit_code(report), **dataclasses.asdict(report)}
    return json.dumps(document, indent=2, ensure_ascii=False, default=str) + "\n"


def show(value: object) -> str:
    r"""
    Format a value for a Markdown table cell.

    Parameters:
        value: the value.

    Returns:
        The value, shortened and with its pipes escaped.

    Examples:
        >>> show(0.12203984838758929)
        '0.12203984838758929'
        >>> show({"type": "Point", "coordinates": [1, 2]})
        '{"type":"Point","coordinates":[1,2]}'
        >>> show("a|b")
        'a\\|b'
        >>> len(show("x" * 100))
        60
    """
    if isinstance(value, dict | list | tuple):
        text = json.dumps(value, separators=(",", ":"), default=str)
    else:
        text = str(value)
    if len(text) > MAX_VALUE_LENGTH:
        text = text[: MAX_VALUE_LENGTH - 1] + "…"
    return text.replace("|", "\\|")


# The icon shown next to each verdict of a city or a file.
ICONS = {
    "SAME": "✅",
    "DIFFERS": "❗",
    "MISSING": "❗",
    "ERROR": "💥",
    "FAILED": "💥",
}

# How a missing or empty value is shown.
EMPTY = "(empty)"


def plural(count: int, word: str, many: str | None = None) -> str:
    """
    Write a count and its noun, singular or plural.

    Parameters:
        count: the count.
        word: the noun, singular.
        many: the plural, when it is not ``word`` + "s".

    Returns:
        The count and its noun.

    Examples:
        >>> plural(1, "city", "cities")
        '1 city'
        >>> plural(3, "file")
        '3 files'
    """
    return f"{count} {word if count == 1 else (many or word + 's')}"


def show_pair(baseline: object, candidate: object) -> tuple[str, str]:
    """
    Format two values for a table, with as few digits as tell them apart.

    Floats get 4 significant digits, or more when 4 would show the same number
    on both sides; the JSON report keeps every digit.

    Parameters:
        baseline: the baseline value.
        candidate: the candidate value.

    Returns:
        Both values, formatted as ``show`` does.

    Examples:
        >>> show_pair(0.15764091537398248, 0.9655352480417755)
        ('0.1576', '0.9655')
        >>> show_pair(0.123456781, 0.123456789)
        ('0.12345678', '0.12345679')
        >>> show_pair(None, 25)
        ('(empty)', '25')
    """
    values = [EMPTY if v is None or v == "" else v for v in (baseline, candidate)]
    texts = [str(v) for v in values]
    if any(isinstance(v, float) for v in values):
        for digits in range(4, 18):
            texts = [
                f"{v:.{digits}g}" if isinstance(v, float) else str(v) for v in values
            ]
            if texts[0] != texts[1]:
                break
    return show(texts[0]), show(texts[1])


def change(baseline: object, candidate: object) -> str:
    """
    Write the change between two numbers, signed.

    Parameters:
        baseline: the baseline value.
        candidate: the candidate value.

    Returns:
        The change with 4 significant digits, or nothing if either is not a
        number.

    Examples:
        >>> change(8.88, 30.1)
        '+21.22'
        >>> change(65.6, 27.4)
        '-38.2'
        >>> change("a", 1.0)
        ''
    """
    numbers = [
        v
        for v in (baseline, candidate)
        if isinstance(v, int | float) and not isinstance(v, bool)
    ]
    if len(numbers) != 2:  # noqa: PLR2004
        return ""
    return f"{numbers[1] - numbers[0]:+.4g}"


def city_verdict(city: CityResult) -> str:
    """
    Summarise a city's result in one word.

    Parameters:
        city: the city's result.

    Returns:
        ``FAILED``, ``ERROR``, ``DIFFERS`` or ``SAME``.
    """
    if city.failure or city.comparison is None:
        return "FAILED"
    verdicts = {f.verdict for f in city.comparison.files}
    if Verdict.ERROR in verdicts:
        return "ERROR"
    if verdicts & {Verdict.DIFFERS, Verdict.MISSING}:
        return "DIFFERS"
    return "SAME"


def short_name(city: City) -> str:
    """
    Name a city by its name and region, for the overview table.

    Parameters:
        city: the city.

    Returns:
        The city and its region, or its country when it has no region.

    Examples:
        >>> from bna.bench.cities import City
        >>> short_name(City("united states", "santa rosa", "new mexico"))
        'santa rosa, new mexico'
        >>> short_name(City("spain", "valencia"))
        'valencia, spain'
    """
    return f"{city.city}, {city.region or city.country}"


def rows_sentence(f: FileComparison) -> str:
    """
    Describe the rows of a compared file on each side.

    Parameters:
        f: the file comparison.

    Returns:
        One sentence.

    Examples:
        >>> rows_sentence(FileComparison("a.csv", Verdict.DIFFERS, rows=(4, 4)))
        '4 rows on each side, all matched.'
        >>> rows_sentence(
        ...     FileComparison("a.csv", Verdict.DIFFERS, rows=(4, 5), only_candidate=1)
        ... )
        '4 rows in the baseline, 5 in the candidate; 0 only in the baseline, 1 only in the candidate.'
    """  # noqa: E501
    baseline, candidate = f.rows
    sides = (
        f"{plural(baseline, 'row')} on each side"
        if baseline == candidate
        else f"{baseline} rows in the baseline, {candidate} in the candidate"
    )
    if f.only_baseline == f.only_candidate == 0:
        return f"{sides}, all matched."
    return (
        f"{sides}; {f.only_baseline} only in the baseline, "
        f"{f.only_candidate} only in the candidate."
    )


def render_file(f: FileComparison, heading: str) -> list[str]:
    """
    Render a file that is not ``SAME``: its rows, columns and changed cells.

    Parameters:
        f: the file comparison.
        heading: the Markdown heading marks of the file, such as ``###``.

    Returns:
        The Markdown lines.
    """
    lines = [f"{heading} `{f.name}`: {f.verdict}", ""]
    if f.verdict == Verdict.MISSING:
        return [
            *lines,
            f"Only in the {f.only_in}, with {plural(max(f.rows), 'row')}.",
            "",
        ]
    if f.verdict == Verdict.ERROR:
        return [*lines, f"Could not be compared: {f.error}", ""]
    lines += [rows_sentence(f), ""]
    if f.unkeyed is not None:
        lines += [
            (
                f"Compared as a multiset ({f.unkeyed}): rows are matched whole, "
                "so the changes are not broken down by column."
            ),
            "",
        ]
    for side, columns in (
        ("baseline", f.columns_only_baseline),
        ("candidate", f.columns_only_candidate),
    ):
        if columns:
            names = ", ".join(f"`{c}`" for c in columns)
            lines += [f"Columns only in the {side}: {names}.", ""]
    if f.changed_cells:
        lines += [
            "| Column | Changed rows | Example key | Baseline | Candidate |",
            "| --- | ---: | --- | ---: | ---: |",
        ]
        for column, count in f.changed_cells.items():
            example = f.examples.get(column)
            if example is None:
                lines.append(f"| `{column}` | {count} | | | |")
                continue
            baseline, candidate = show_pair(example.baseline, example.candidate)
            # The key is never shortened: it is how to find the row.
            key = ", ".join(example.key).replace("|", "\\|")
            lines.append(
                f"| `{column}` | {count} | `{key}` | {baseline} | {candidate} |"
            )
        lines.append("")
    return lines


def render_scores(scores: tuple[ScoreChange, ...] | None) -> list[str]:
    """
    Render the changed scores, with the change of each.

    Parameters:
        scores: the changed scores, or ``None`` when they were not compared.

    Returns:
        The Markdown lines.
    """
    if scores is None:
        return ["Not compared: no `neighborhood_overall_scores.csv` on one side.", ""]
    if not scores:
        return ["Unchanged.", ""]
    lines = [
        "| Score | Baseline | Candidate | Change |",
        "| --- | ---: | ---: | ---: |",
    ]
    for s in scores:
        baseline, candidate = show_pair(s.baseline, s.candidate)
        lines.append(
            f"| `{s.score_id}` | {baseline} | {candidate} "
            f"| {change(s.baseline, s.candidate)} |"
        )
    return [*lines, ""]


def render_not_compared(names: tuple[str, ...]) -> list[str]:
    """
    Name the files that were not compared, grouping the Shapefile parts.

    Parameters:
        names: the file names.

    Returns:
        The Markdown lines, empty when every file was compared.

    Examples:
        >>> render_not_compared(("ways.dbf", "ways.shp", "notes.txt"))
        ['Not compared: the Shapefile of `ways`, which duplicates its GeoJSON layer; `notes.txt`.', '']
    """  # noqa: E501
    if not names:
        return []
    paths = [pathlib.PurePath(n) for n in names]
    shapefile = [p.suffix in rules.NOT_COMPARED_SUFFIXES for p in paths]
    stems = sorted({p.stem for p, s in zip(paths, shapefile, strict=True) if s})
    others = [p.name for p, s in zip(paths, shapefile, strict=True) if not s]
    parts = []
    if stems:
        listed = ", ".join(f"`{s}`" for s in stems)
        parts.append(
            f"the Shapefile of {listed}, which duplicates its GeoJSON layer"
            if len(stems) == 1
            else f"the Shapefiles of {listed}, which duplicate their GeoJSON layers"
        )
    parts += [f"`{n}`" for n in others]
    return [f"Not compared: {'; '.join(parts)}.", ""]


def render_same_files(files: tuple[FileComparison, ...]) -> list[str]:
    """
    List the ``SAME`` files with their rows, on one line.

    Parameters:
        files: the file comparisons.

    Returns:
        The Markdown lines, empty when no file is ``SAME``.
    """
    same = [f for f in files if f.verdict == Verdict.SAME]
    if not same:
        return []
    listed = ", ".join(f"`{f.name}` ({f.rows[0]})" for f in same)
    return [f"**SAME** ({plural(len(same), 'file')}, rows per side): {listed}.", ""]


def render_folder(result: FolderComparison, heading: str) -> list[str]:
    """
    Render the comparison of two export folders: scores, then files.

    Parameters:
        result: the comparison.
        heading: the Markdown heading marks of its sections, such as ``##``.

    Returns:
        The Markdown lines.
    """
    changed = [f for f in result.files if f.verdict != Verdict.SAME]
    if not changed:
        scores = {
            None: "The scores were not compared (no scores file).",
            (): "The scores are unchanged.",
        }.get(result.scores, "")
        return [
            f"All {plural(len(result.files), 'compared file')} are `SAME`. {scores}",
            "",
            *render_same_files(result.files),
            *render_not_compared(result.not_compared),
        ]
    same = len(result.files) - len(changed)
    lines = [f"{heading} Scores", "", *render_scores(result.scores)]
    lines += [f"{heading} Files ({len(changed)} changed, {same} `SAME`)", ""]
    for f in changed:
        lines += render_file(f, heading + "#")
    return [
        *lines,
        *render_same_files(result.files),
        *render_not_compared(result.not_compared),
    ]


def compare_headline(report: CompareReport) -> str:
    """
    Sum up a ``compare`` report in one line.

    Parameters:
        report: the report.

    Returns:
        The line.
    """
    if exit_code(report) == 0:
        return f"{ICONS['SAME']} {NO_CHANGE}"
    files = report.result.files
    counts = {v: sum(f.verdict == v for f in files) for v in Verdict}
    differ = counts[Verdict.DIFFERS] + counts[Verdict.MISSING]
    parts = []
    if differ:
        verb = "differs" if differ == 1 else "differ"
        parts.append(f"**{differ} of {plural(len(files), 'file')} {verb}**")
    if counts[Verdict.ERROR]:
        parts.append(f"**{counts[Verdict.ERROR]} could not be compared**")
    parts.append(f"{counts[Verdict.SAME]} `SAME`")
    icon = ICONS["ERROR"] if counts[Verdict.ERROR] else ICONS["DIFFERS"]
    return f"{icon} {', '.join(parts)}."


def render_compare(report: CompareReport) -> list[str]:
    """
    Render the report of ``bna-bench compare``.

    Parameters:
        report: the report.

    Returns:
        The Markdown lines.
    """
    return [
        "# bna-bench compare",
        "",
        compare_headline(report),
        "",
        f"- **Baseline**: `{report.baseline}`",
        f"- **Candidate**: `{report.candidate}`",
        f"- **Tolerance**: {report.tolerance:g}",
        "",
        *render_folder(report.result, "##"),
    ]


def run_headline(report: RunReport, verdicts: list[str]) -> str:
    """
    Sum up a ``run`` report in one line, with the count of each verdict.

    Parameters:
        report: the report.
        verdicts: the verdict of each city.

    Returns:
        The line (Requirements 3.5 and 8.3).
    """
    differ = verdicts.count("DIFFERS")
    same = verdicts.count("SAME")
    failed = len(verdicts) - differ - same
    timing = sum(1 for c in report.cities if c.timing_failure)
    cities = plural(len(verdicts), "city", "cities")
    if exit_code(report) == 0:
        return f"{ICONS['SAME']} {NO_CHANGE} {same} of {cities} `SAME`."
    verb = "differs" if differ == 1 else "differ"
    parts = [f"**{differ} of {cities} {verb}**" if differ else "no city differs"]
    if failed:
        parts.append(f"**{failed} failed**")
    if timing:
        parts.append(f"**timing failed for {plural(timing, 'city', 'cities')}**")
    parts.append(f"{same} `SAME`")
    icon = ICONS["FAILED"] if failed or timing else ICONS["DIFFERS"]
    return f"{icon} {', '.join(parts)}."


def timing_cell(city: CityResult) -> str:
    """
    Sum up a city's timing for the overview table.

    Parameters:
        city: the city's result.

    Returns:
        The change of each order, ``failed``, or a dash when not timed.
    """
    if city.timing_failure:
        return "failed"
    return " / ".join(f"{t.relative:+.1%}" for t in city.timings) or "—"


def overall_cell(city: CityResult) -> str:
    """
    Show a city's overall score change for the overview table.

    Parameters:
        city: the city's result.

    Returns:
        Both values and the change, ``unchanged``, or a dash.
    """
    if city.comparison is None or city.comparison.scores is None:
        return "—"
    for s in city.comparison.scores:
        if s.score_id == "overall_score":
            baseline, candidate = show_pair(s.baseline, s.candidate)
            return f"{baseline} → {candidate} ({change(s.baseline, s.candidate)})"
    return "unchanged"


def render_overview(report: RunReport, verdicts: list[str]) -> list[str]:
    """
    Render one row per city: verdict, overall score, files and timing.

    Parameters:
        report: the report.
        verdicts: the verdict of each city.

    Returns:
        The Markdown lines.
    """
    header = "| City | Result | Overall score | Files changed |"
    rule = "| --- | --- | --- | ---: |"
    if report.timer is not None:
        header += " Candidate vs baseline (A-B / B-A) |"
        rule += " ---: |"
    lines = [header, rule]
    for city, verdict in zip(report.cities, verdicts, strict=True):
        files = (
            "—"
            if city.comparison is None
            else str(sum(f.verdict != Verdict.SAME for f in city.comparison.files))
        )
        row = (
            f"| {short_name(city.city)} | {ICONS[verdict]} {verdict} "
            f"| {overall_cell(city)} | {files} |"
        )
        if report.timer is not None:
            row += f" {timing_cell(city)} |"
        lines.append(row)
    return [*lines, ""]


def render_timings(report: RunReport) -> list[str]:
    """
    Render the timings of a run, without any verdict.

    Parameters:
        report: the report.

    Returns:
        The Markdown lines, empty when the runs were not timed.
    """
    if report.timer is None:
        return []
    stage = (
        "full pipeline (import, compute, export)"
        if report.options.get("full_pipeline")
        else "compute stage"
    )
    lines = [
        "## Timing",
        "",
        (
            f"{report.timer}, {stage}, {report.options.get('runs')} runs after 1 "
            "warm-up, in both orders (A-B runs the baseline first). Read each "
            "change against the ± spread of both orders."
        ),
        "",
        "| City | Order | Baseline | Candidate | Candidate vs baseline |",
        "| --- | --- | ---: | ---: | ---: |",
    ]
    for city in report.cities:
        lines.extend(
            f"| {short_name(city.city) if i == 0 else ''} | {t.order} "
            f"| {t.baseline.mean:.2f} ± {t.baseline.stdev:.2f} s "
            f"| {t.candidate.mean:.2f} ± {t.candidate.stdev:.2f} s "
            f"| {t.relative:+.1%} |"
            for i, t in enumerate(city.timings)
        )
    lines.append("")
    failures = [c for c in report.cities if c.timing_failure]
    if failures:
        lines.extend(
            f"- {c.city.label}: timing failed: {c.timing_failure}" for c in failures
        )
        lines.append("")
    return lines


def options_sentence(options: Mapping[str, object]) -> str:
    """
    Describe the options of a run in one sentence.

    Parameters:
        options: the options recorded in the report.

    Returns:
        The sentence, without its final full stop.

    Examples:
        >>> options_sentence({"runs": 1, "lodes_year": 2022, "db_cores": 4,
        ...                   "db_memory": 4096})
        'results only (not timed); LODES 2022; database configured for 4 cores and 4096 MB'
    """  # noqa: E501
    runs = options.get("runs") or 1
    parts = [
        f"{runs} timed runs per ref and order"
        if isinstance(runs, int) and runs > 1
        else "results only (not timed)"
    ]
    for key, label in (
        ("lodes_year", "LODES"),
        ("worldpop_year", "WorldPop"),
        ("with_parts", "parts"),
    ):
        if options.get(key):
            parts.append(f"{label} {options[key]}")
    if options.get("db_cores") and options.get("db_memory"):
        parts.append(
            f"database configured for {options['db_cores']} cores and "
            f"{options['db_memory']} MB"
        )
    return "; ".join(parts)


def started_at(started: str) -> str:
    """
    Write when a run started, to the minute.

    Parameters:
        started: the start, in ISO 8601.

    Returns:
        The date and time, with the time zone.

    Examples:
        >>> started_at("2026-12-06T05:11:30+00:00")
        '2026-12-06 05:11 UTC'
    """
    moment = datetime.datetime.fromisoformat(started)
    return f"{moment:%Y-%m-%d %H:%M} {moment.tzname() or ''}".rstrip()


def render_details(report: RunReport) -> list[str]:
    """
    Render the refs, options and run folder of a run.

    Parameters:
        report: the report.

    Returns:
        The Markdown lines.
    """
    return [
        "## Run details",
        "",
        f"- **Baseline**: `{report.baseline.ref}` at `{report.baseline.sha}`",
        f"- **Candidate**: `{report.candidate.ref}` at `{report.candidate.sha}`",
        f"- **Started**: {started_at(report.started)}",
        f"- **Options**: {options_sentence(report.options)}",
        f"- **Tolerance**: {report.tolerance:g}",
        f"- **Run folder**: `{report.run_dir}` (exports, logs, `report.json`)",
        *(
            [f"- **Inputs**: `{report.inputs_dir}` (reused by later runs)"]
            if report.inputs_dir
            else []
        ),
        "",
    ]


def render_settings(report: RunReport) -> list[str]:
    """
    Render the database settings, warning about those not in effect.

    Parameters:
        report: the report.

    Returns:
        The Markdown lines.
    """
    settings = report.settings
    lines = ["## Database settings", ""]
    if settings is None:
        return [*lines, "⚠️ The database settings could not be read."]
    if not settings:
        return [*lines, "No setting written by `bna configure` was found."]
    not_applied = [s for s in settings if s.status != "applied"]
    if not_applied:
        verb = "is" if len(not_applied) == 1 else "are"
        consequence = (
            ", so the timings do not reflect a tuned database"
            if report.timer is not None
            else ""
        )
        lines.append(
            f"⚠️ {plural(len(not_applied), 'setting')} written by `bna configure` "
            f"{verb} not in effect{consequence}:"
        )
    else:
        lines.append(
            f"All {plural(len(settings), 'setting')} written by `bna configure` "
            "are in effect:"
        )
    lines += [
        "",
        "| Setting | Written | In effect | Status |",
        "| --- | --- | --- | --- |",
    ]
    lines.extend(
        f"| {s.name} | {s.written} | {s.in_effect} | "
        f"{s.status if s.status == 'applied' else '⚠️ ' + s.status} |"
        for s in settings
    )
    return lines


def render_run(report: RunReport) -> list[str]:
    """
    Render the report of ``bna-bench run``.

    The overview comes first, then each city that is not ``SAME``, the ``SAME``
    cities, the timings, the run's details and, last, the database settings.

    Parameters:
        report: the report.

    Returns:
        The Markdown lines.
    """
    verdicts = [city_verdict(c) for c in report.cities]
    lines = [
        (
            f"# bna-bench: `{report.candidate.ref}` ({report.candidate.short}) vs "
            f"`{report.baseline.ref}` ({report.baseline.short})"
        ),
        "",
        run_headline(report, verdicts),
        "",
        *(line for w in report.warnings for line in (f"⚠️ {w}", "")),
        *render_overview(report, verdicts),
    ]
    ordered = sorted(
        zip(report.cities, verdicts, strict=True), key=lambda cv: cv[1] == "SAME"
    )
    for city, verdict in ordered:
        lines += [f"## {ICONS[verdict]} {city.city.label}: {verdict}", ""]
        if city.comparison is None:
            lines += [f"{city.failure}", ""]
            continue
        lines += render_folder(city.comparison, "###")
    return [
        *lines,
        *render_timings(report),
        *render_details(report),
        *render_settings(report),
    ]


def render_markdown(report: CompareReport | RunReport) -> str:
    """
    Render a report as Markdown.

    Parameters:
        report: the report.

    Returns:
        The Markdown document.
    """
    lines = (
        render_compare(report)
        if isinstance(report, CompareReport)
        else render_run(report)
    )
    return "\n".join(lines).rstrip() + "\n"
