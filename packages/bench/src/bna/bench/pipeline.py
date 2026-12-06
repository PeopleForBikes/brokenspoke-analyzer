"""
Run the analysis of a city with one tree's ``bna``.

The inputs are prepared once per city, with the baseline tree, into a data
folder both trees then read. Each tree then resets the database, imports,
computes and exports. ``bna run`` is not used: it would prepare the inputs again
with each tree's own code, and the trees could then read different inputs.
"""

import dataclasses
lazy import pathlib

from bna.bench import process
lazy from bna.bench.cities import City


@dataclasses.dataclass(frozen=True)
class AnalysisOptions:
    """
    The options given to both trees.

    Parameters:
        database_url: the database, passed as ``DATABASE_URL``.
        cache_dir: the download cache of ``bna prepare``, in the work directory.
        lodes_year: the year of the US job data; ``bna``'s default when ``None``.
        worldpop_year: the year of the WorldPop data; ``bna``'s default when
            ``None``.
        with_parts: the parts of the analysis to compute; all when empty.
    """

    database_url: str
    cache_dir: pathlib.Path
    lodes_year: int | None = None
    worldpop_year: int | None = None
    with_parts: tuple[str, ...] = ()


def tree_of(bna: pathlib.Path) -> pathlib.Path:
    """
    Return the tree a ``bna`` executable belongs to.

    Parameters:
        bna: ``<tree>/.venv/bin/bna``.

    Returns:
        The tree.

    Examples:
        >>> import pathlib
        >>> tree_of(pathlib.Path("/cache/trees/abc/.venv/bin/bna")).as_posix()
        '/cache/trees/abc'
    """
    return bna.parents[2]


def input_dir(city: City, data_dir: pathlib.Path) -> pathlib.Path:
    """
    Return the folder ``bna prepare`` fills for a city.

    Parameters:
        city: the city.
        data_dir: the data folder given to ``bna prepare``.

    Returns:
        ``<data_dir>/<slug>``.
    """
    return data_dir / city.slug


def prepare_command(
    bna: pathlib.Path, city: City, data_dir: pathlib.Path, options: AnalysisOptions
) -> list[str]:
    """
    Build the ``bna prepare`` command of a city.

    Parameters:
        bna: the tree's ``bna`` executable.
        city: the city.
        data_dir: the data folder.
        options: the analysis options.

    Returns:
        The command.
    """
    command = [
        str(bna),
        "prepare",
        "--data-dir",
        str(data_dir),
        "--cache-dir",
        str(options.cache_dir),
    ]
    if options.lodes_year is not None:
        command += ["--lodes-year", str(options.lodes_year)]
    if options.worldpop_year is not None:
        command += ["--worldpop-year", str(options.worldpop_year)]
    return [*command, *city.arguments()]


def reset_command(bna: pathlib.Path) -> list[str]:
    """
    Build the command that resets the database before a run.

    Parameters:
        bna: the tree's ``bna`` executable.

    Returns:
        The command.
    """
    return [str(bna), "configure", "reset"]


def import_command(
    bna: pathlib.Path, city: City, data_dir: pathlib.Path, options: AnalysisOptions
) -> list[str]:
    """
    Build the ``bna import all`` command of a city.

    Parameters:
        bna: the tree's ``bna`` executable.
        city: the city.
        data_dir: the data folder.
        options: the analysis options.

    Returns:
        The command.
    """
    command = [str(bna), "import", "all", "--data-dir", str(input_dir(city, data_dir))]
    if options.lodes_year is not None:
        command += ["--lodes-year", str(options.lodes_year)]
    return [*command, *city.arguments()]


def compute_command(
    bna: pathlib.Path, city: City, data_dir: pathlib.Path, options: AnalysisOptions
) -> list[str]:
    """
    Build the ``bna compute`` command of a city.

    Parameters:
        bna: the tree's ``bna`` executable.
        city: the city.
        data_dir: the data folder.
        options: the analysis options.

    Returns:
        The command.
    """
    command = [str(bna), "compute", "--data-dir", str(input_dir(city, data_dir))]
    for part in options.with_parts:
        command += ["--with-parts", part]
    return [*command, *city.arguments()[:3]]


def export_command(bna: pathlib.Path, export_dir: pathlib.Path) -> list[str]:
    """
    Build the command that exports the results into a folder.

    Parameters:
        bna: the tree's ``bna`` executable.
        export_dir: the export folder.

    Returns:
        The command.
    """
    return [str(bna), "export", "local-custom", str(export_dir)]


def environment(options: AnalysisOptions) -> dict[str, str]:
    """
    Return the environment of the ``bna`` commands.

    Parameters:
        options: the analysis options.

    Returns:
        The current environment with ``DATABASE_URL`` set and ``VIRTUAL_ENV``
        removed.
    """
    return process.environment(
        {"DATABASE_URL": options.database_url}, remove=["VIRTUAL_ENV"]
    )


def prepare(
    bna: pathlib.Path,
    city: City,
    data_dir: pathlib.Path,
    options: AnalysisOptions,
    log: pathlib.Path,
) -> int:
    """
    Prepare a city's inputs, once, for both trees.

    Parameters:
        bna: the baseline tree's ``bna`` executable.
        city: the city.
        data_dir: the data folder shared by both trees.
        options: the analysis options.
        log: the log file.

    Returns:
        The exit code of ``bna prepare``.
    """
    options.cache_dir.mkdir(parents=True, exist_ok=True)
    return process.run(
        prepare_command(bna, city, data_dir, options),
        cwd=tree_of(bna),
        log=log,
        env=environment(options),
    )


def analyse(
    bna: pathlib.Path,
    city: City,
    data_dir: pathlib.Path,
    export_dir: pathlib.Path,
    options: AnalysisOptions,
    log: pathlib.Path,
) -> int:
    """
    Analyse a city with one tree: reset, import, compute, export.

    Parameters:
        bna: the tree's ``bna`` executable.
        city: the city.
        data_dir: the data folder shared by both trees.
        export_dir: the folder to export the results into.
        options: the analysis options.
        log: the log file.

    Returns:
        0, or the exit code of the first stage that failed.
    """
    export_dir.mkdir(parents=True, exist_ok=True)
    for command in (
        reset_command(bna),
        import_command(bna, city, data_dir, options),
        compute_command(bna, city, data_dir, options),
        export_command(bna, export_dir),
    ):
        code = process.run(command, cwd=tree_of(bna), log=log, env=environment(options))
        if code != 0:
            return code
    return 0
