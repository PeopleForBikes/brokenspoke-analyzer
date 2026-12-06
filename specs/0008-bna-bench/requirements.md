# Requirements Document: bna-bench

## Introduction

`bna-bench` compares a branch of the analyzer against a baseline, on the results
first and on speed second, and produces a report a reviewer can read and an
agent can paste into a pull request. The spike (`spike.md`, Conditional Go,
2026-12-05) showed that a reliable baseline needs knowledge an agent or a person
does not have at hand: exports that differ between two runs of the same code,
timings whose noise hides most effects, inputs that must be identical for both
sides, and a sandbox without Docker. Most v4 pull requests change the
methodology on purpose, so the tool's first job is to say _what_ changed (which
files, columns, rows and scores), and to say plainly when nothing did.

The tool is a new workspace member, `packages/bench` (distribution `bna-bench`,
package `bna.bench`, console script `bna-bench`). It offers two commands:
`compare`, which compares two export folders with no git or database involved,
and `run`, which builds both refs in isolated trees, runs the analysis for a set
of cities on the same inputs, compares the exports and, on request, times the
runs. It runs inside the agent sandbox against a database started by a person.

**In scope**:

- Semantic comparison of two export folders (CSV and GeoJSON), with
  normalisation rules kept in code, and a Markdown and a JSON report; the
  Markdown is rendered for the terminal when standard output is one.
- Running a baseline ref and a candidate ref, in isolated, reusable `git`
  worktrees, over a CSV of cities, on shared inputs, against `DATABASE_URL`.
- Optional timing, with hyperfine when it is installed and a built-in timer
  otherwise: warm-up, several runs, both orders, the compute stage by default,
  mean ± σ with no verdict.
- Packaging as a workspace member that follows the repository's conventions.

**Out of scope**:

- Starting, stopping or restarting the database (no Docker or Docker Compose
  option).
- Applying the settings `bna configure` writes, by reloading or restarting the
  server. Today `bna configure` writes them with `ALTER SYSTEM` and never
  reloads the server, so they do not take effect
  ([#1331](https://github.com/PeopleForBikes/brokenspoke-analyzer/issues/1331)).
  Measured there, they change run times by about 1 % or less on XS to M cities.
  This tool does not depend on #1331: it reports the settings in effect, whether
  they were applied or not.
- Fetching refs from GitHub: a person fetches or rebases branches beforehand.
- Comparing a branch that does not contain the baseline (not up to date).
- A judgement of "slower" or "faster" (thresholds), until there is timing data
  from larger cities.
- The v4 → v5 stretch goal: geometry tolerance and column mappings between
  output formats. Nothing in `compare` prevents adding them later.
- A separate renderer of the JSON report; it may come later if it adds value.
- A page on the documentation website; it comes in a later pull request.
- Several runs at the same time: runs are serial. Two runs against the same
  database would reset each other's tables, and nothing prevents it.
- Comparing Shapefiles (they duplicate the GeoJSON layers), running in CI, and
  comparing database tables directly.

## Glossary

- **Baseline**: the ref the candidate is compared against; `main` by default.
- **Candidate**: the ref under review, usually a pull request branch.
- **Tree**: a `git worktree` of one commit, with its own virtual environment, in
  which `bna` is run.
- **Export folder**: the files `bna` exports for one city (CSV, GeoJSON,
  Shapefile), as written by `bna export local-custom`.
- **Comparator**: the part of the tool that compares two export folders.
- **Natural key**: the column or columns that identify a row of an exported file
  across runs (for example `road_id`, `geoid20`, or the pair
  `source_blockid20, target_blockid20`).
- **Set-like column**: an array column whose order carries no meaning (for
  example `road_ids`, `blockid20`), compared as a sorted list.
- **Tolerance**: the relative and absolute difference under which two numbers
  are considered equal, unless both are integers.
- **Corpus**: the cities a run uses: the cities of a CSV file (such as the
  `integration/e2e-cities-*.csv` files), or a single city.
- **Order**: the sequence in which the two trees are timed: baseline then
  candidate (A-B), or candidate then baseline (B-A).
- **Work directory**: the folder that holds the trees, the shared inputs, the
  exports and the reports; outside the repository, in the user cache directory,
  by default.

## Requirements

### Requirement 1: Compare two export folders

**User Story:** As a reviewer, I want to compare two export folders, so that I
know whether two runs produced the same results, whatever produced them.

#### Acceptance Criteria

1. WHEN a user runs `bna-bench compare <baseline-dir> <candidate-dir>`, the
   system SHALL compare every CSV and GeoJSON file found in either folder.
2. The system SHALL give each compared file one verdict: `SAME`, `DIFFERS`, or
   `MISSING` (present in one folder only, naming the folder that has it).
3. The system SHALL list the Shapefile files of both folders as not compared.
4. The system SHALL NOT need git, a database, or network access to compare two
   export folders.
5. IF either folder does not exist or is not a directory, THEN the system SHALL
   stop with an error naming the folder.
6. IF a file cannot be parsed as CSV or GeoJSON, THEN the system SHALL report
   that file as an error, naming it, and go on with the other files.
7. IF neither folder holds a CSV or GeoJSON file, THEN the system SHALL stop
   with an error, exit code 2, rather than report that nothing changed.

### Requirement 2: Ignore the differences that are not results

**User Story:** As a reviewer, I want the comparison to ignore row order, array
order, random identifiers and floating-point noise, so that two runs of the same
code are reported as `SAME`.

#### Acceptance Criteria

1. The system SHALL match the rows of a file by its natural key when the file
   has one, regardless of their order in the file.
2. WHERE a file has no natural key, the system SHALL compare its rows as
   multisets, regardless of their order.
3. The system SHALL compare set-like columns regardless of the order of their
   elements.
4. The system SHALL skip the columns listed as ignored (such as `tdg_id`, a
   random identifier in exports made before #1328).
5. The system SHALL consider two numbers equal when they differ by no more than
   the tolerance, relative or absolute; the default tolerance SHALL be `1e-9`.
   Two integers SHALL be equal only when they are exactly equal, and a digit
   string with a leading zero SHALL be compared as text.
6. WHEN a user passes `--tolerance <value>`, the system SHALL use that value
   instead of the default.
7. The system SHALL compare geometries exactly.
8. WHEN two export folders come from two runs of the same commit on the same
   inputs, the system SHALL report every compared file as `SAME`.

### Requirement 3: Report what changed

**User Story:** As a reviewer of a methodology change, I want the report to say
which files, columns, rows and scores changed and by how much, so that I can
judge whether the change is the intended one.

#### Acceptance Criteria

1. For each file, the system SHALL report the number of rows on each side.
2. For each `DIFFERS` file, the system SHALL report the number of rows found
   only in the baseline, the number found only in the candidate, the columns
   found only on one side, and, for a file whose rows are matched by key, the
   number of changed cells per column. WHERE a file's rows cannot be matched by
   key (no natural key, a key column missing on one side, or a key that is not
   unique), the system SHALL compare them as multisets and say so, with the
   reason, instead of breaking the changes down by column.
3. For each column with changed cells, the system SHALL give one example: the
   row's key, the baseline value and the candidate value.
4. WHEN both folders contain `neighborhood_overall_scores.csv`, the system SHALL
   report every score whose normalized value changed, with both values, or state
   that the scores are unchanged.
5. WHEN every compared file is `SAME`, the system SHALL state plainly that the
   candidate changed no result in the compared files.
6. The system SHALL write the report on standard output: WHEN standard output is
   a terminal, rendered for the terminal (headings, tables and colours drawn
   from the Markdown); otherwise, as Markdown.
7. The system SHALL also write the same content as a JSON file, at a path given
   with `--json <path>` for `compare`, and in the run's folder for `run`.
8. WHERE `--format markdown` is given, the system SHALL write the report as
   Markdown even on a terminal; WHERE `--format rich` is given, it SHALL render
   it for the terminal even when standard output is not one. Any file the system
   writes (`report.md` in the run's folder) SHALL stay Markdown.

### Requirement 4: Exit codes

**User Story:** As an agent or a script, I want the exit code to say whether the
results differ, so that I can act on it without parsing the report.

#### Acceptance Criteria

1. WHEN every compared file is `SAME`, the system SHALL exit with code 0.
2. WHEN at least one file is `DIFFERS` or `MISSING`, and no error occurred, the
   system SHALL exit with code 1.
3. IF an error prevented a complete comparison (a file that cannot be parsed, a
   city that failed to run, a missing tool or database), THEN the system SHALL
   exit with code 2.

### Requirement 5: Choose what to compare

**User Story:** As a pull request author, I want to compare my branch against
`main`, so that the comparison shows only my branch's changes.

#### Acceptance Criteria

1. WHEN a user runs `bna-bench run <candidate-ref>`, the system SHALL use the
   local `main` as the baseline.
2. WHEN a user passes `--baseline <ref>`, the system SHALL use that ref as the
   baseline instead of `main`.
3. The system SHALL resolve both refs to commits from the local repository only,
   without fetching from a remote.
4. IF a ref does not resolve to a commit, THEN the system SHALL stop with an
   error naming the ref, before creating any tree.
5. IF the baseline commit is not an ancestor of the candidate commit, THEN the
   system SHALL stop with an error saying that the candidate must be rebased on
   or merged with the baseline, before creating any tree.
6. The system SHALL record both refs and their commit hashes in the report.

### Requirement 6: Isolated, reusable trees

**User Story:** As a developer, I want each ref to run from its own tree, so
that my working tree is untouched and both refs never mix their code.

#### Acceptance Criteria

1. The system SHALL run each ref from its own detached `git worktree` of the
   resolved commit, with its own virtual environment, inside the work directory.
2. The system SHALL NOT check out, modify or stash anything in the user's
   working tree.
3. WHEN a tree for the same commit already exists and is complete, the system
   SHALL reuse it without recreating its virtual environment.
4. IF creating a tree or its virtual environment fails, THEN the system SHALL
   stop with an error naming the ref, and SHALL NOT reuse that incomplete tree
   later.
5. The work directory SHALL be the `bna-bench` folder of the user cache
   directory by default, and the path given with `--work-dir <path>` otherwise.
6. IF the work directory is inside the repository's working tree, THEN the
   system SHALL stop with an error before creating any tree, since the
   repository's linters and formatters would then process the trees.
7. WHEN a user runs `bna-bench clean`, the system SHALL remove the trees it
   created, through `git worktree remove`, and the rest of the work directory.

### Requirement 7: Cities and shared inputs

**User Story:** As a pull request author, I want to choose the cities and be
sure both refs read the same inputs, so that the comparison exercises my change
and nothing else differs.

#### Acceptance Criteria

1. WHEN a user passes `--cities <csv>`, the system SHALL read the cities from
   that CSV file, with the columns `country`, `region`, `city` and `fips_code`,
   ignoring any other column.
2. WHEN a user passes one city as `<country> <city> [region] [fips_code]`, as
   for `bna run`, the system SHALL use that city alone.
3. The system SHALL prepare each city's inputs once, in a data directory shared
   by both trees, and run both trees on those same inputs. Later runs with the
   same input options SHALL reuse that directory (Requirement 10.7).
4. WHERE the user passes `--lodes-year`, `--worldpop-year` or `--with-parts`,
   the system SHALL apply the same values to both trees.
5. IF neither a cities file nor a city is given, or both are, THEN the system
   SHALL stop with an error before creating any tree, giving the
   `integration/e2e-cities-*.csv` files as examples of a cities file.
6. IF the cities file does not exist, or lacks one of the required columns, THEN
   the system SHALL stop with an error before creating any tree.
7. The report SHALL list the cities compared.

### Requirement 8: Compare the results of both refs

**User Story:** As a reviewer, I want one command to run both refs over the
corpus and compare their exports, so that the pull request carries the evidence.

#### Acceptance Criteria

1. For each city, the system SHALL run the full analysis once per tree, with the
   database reset before each run, and export the results into the run's folder,
   one export folder per city and per ref.
2. For each city, the system SHALL compare the baseline's export folder with the
   candidate's, as in Requirements 1 to 3.
3. The system SHALL write one report covering every city, with a per-city
   verdict and a summary line giving how many cities are `SAME` and how many
   `DIFFERS`.
4. IF a run fails for a city on either tree, THEN the system SHALL record the
   failure and the path of its log in the report, go on with the other cities,
   and exit with code 2.
5. The system SHALL keep each run's exports, logs and reports in its own folder
   of the work directory, named after the date, time and both commits.
6. IF neither tree exported a CSV or GeoJSON file for a city, THEN the system
   SHALL record that city as failed, naming both logs, rather than as `SAME`.

### Requirement 9: Time both refs (optional)

**User Story:** As the author of a performance change, I want both refs timed
several times in both orders, so that I can see a change and the noise around
it.

#### Acceptance Criteria

1. WHILE `--runs` is 1 (the default), the system SHALL compare the results only
   and SHALL NOT time the runs.
2. WHEN `--runs <n>` is 2 or more, the system SHALL time each tree `n` times per
   city, after one untimed warm-up run per tree.
3. WHEN timing, the system SHALL time both orders, baseline then candidate and
   candidate then baseline.
4. WHEN timing, the system SHALL by default time only the compute stage, with
   the database reset and the inputs imported, untimed, before each timed run.
5. WHERE the user passes `--full-pipeline`, the system SHALL time the whole
   analysis instead of the compute stage.
6. WHEN timing, the system SHALL report, per city, per ref and per order, the
   wall-clock mean, the standard deviation and the number of runs, and the
   relative difference of the candidate against the baseline.
7. The system SHALL NOT label a timing difference as faster, slower or
   significant.
8. WHILE hyperfine is installed, the system SHALL time the runs with hyperfine
   and keep its JSON exports in the run's folder.
9. IF `--runs` is 2 or more and hyperfine is not installed, THEN the system
   SHALL show a warning once, and time the runs with a built-in timer that
   follows the same warm-up, runs, orders and untimed preparation.
10. WHEN timing, the system SHALL state in the report which timer was used.

### Requirement 10: Run inside the agent sandbox

**User Story:** As an agent working in the nono sandbox, I want to run the bench
against a database a person started, so that I can produce the evidence without
Docker.

#### Acceptance Criteria

1. The system SHALL connect to the database given by `DATABASE_URL` only, and
   SHALL NOT start, stop or restart a database container.
2. IF `DATABASE_URL` is not set, or the database cannot be reached, THEN the
   system SHALL stop with an error that suggests starting it with
   `just compose-up`, before creating any tree.
3. The system SHALL write only inside the work directory, the git metadata of
   the worktrees it creates, and the caches the tools it runs already keep
   (`bna`'s download cache and `uv`'s package cache), apart from the database it
   is given.
4. Before the first analysis run, the system SHALL configure the database with
   `bna configure custom`, using the cores given with `--db-cores` (default 4),
   the memory in MB given with `--db-memory` (default 4096), and the user of
   `DATABASE_URL`.
5. The system SHALL record in the report the value in effect of every database
   setting that `bna configure custom` writes, as the server reports it.
6. IF the value in effect of a setting differs from the value
   `bna configure custom` wrote (not reloaded, or waiting for a restart), THEN
   the system SHALL show a warning in the report naming each such setting, its
   value in effect and the value written, and SHALL go on.
7. The system SHALL reuse cached data wherever it can, so that runs do not fill
   the disk: downloads come from `bna`'s own download cache and packages from
   `uv`'s cache, both shared with the user's other work, and a city's prepared
   inputs are kept in the work directory and reused by every later run with the
   same input options, until `bna-bench clean` removes them.

### Requirement 11: A workspace member like the others

**User Story:** As a maintainer, I want `bna-bench` packaged like the other
members, so that it is tested, linted and released the same way.

#### Acceptance Criteria

1. The tool SHALL be the workspace member `packages/bench`, distribution
   `bna-bench`, importable as `bna.bench`, installing the console script
   `bna-bench`.
2. The member SHALL depend on `bna-lib` and `bna-cli` through uv workspace
   sources, and SHALL NOT be a dependency of any other member.
3. WHEN a user runs `bna-bench --version`, the system SHALL print the
   distribution's version and exit.
4. The repository's quality command, `just ci`, SHALL lint, type-check, test and
   check the wheel of the new member like the other members.
