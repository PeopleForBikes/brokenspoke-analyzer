# Implementation Plan: Connect census blocks only through a low-stress route

## Overview

Build in the order the connectivity step runs: the settings, then the block
roads, the starting roads of the low-stress search, and the low-stress flag of
each pair. Each SQL task ends with `just lint-sql`. `just ci` closes the code
work. The checks on real cities and the timing need Docker, the Census hosts and
several hours, so Grace runs them in her own terminal after the code is
committed. Their results go in the pull request description.

All SQL paths are under `packages/lib/src/bna/lib/scripts/sql/connectivity/`.

## Tasks

- [x] 1. Settings for the road rule
  - [x] 1.1 Add `min_inside_length: int = 1` and `min_band_share: float = 0.5`
        to `BlockRoad` in `packages/lib/src/bna/lib/core/compute.py`, each with
        a one-line comment, after `min_length`.
    - _Requirements: 5.1_
  - [x] 1.2 In `connectivity()` (same file), pass `block_road_min_inside_length`
        and `block_road_min_band_share` in the bind parameters of
        `census_blocks.sql`.
    - _Requirements: 5.2_
  - [x] 1.3 Add the two lint placeholders `block_road_min_inside_length = 1` and
        `block_road_min_band_share = 0.5` to
        `[tool.sqlfluff.templater.placeholder]` in the root `pyproject.toml`,
        next to `block_road_min_length`.
    - _Requirements: 5.3_

- [x] 2. Block roads in `census_blocks.sql`
  - Rewrite the `UPDATE … SET road_ids` of the "add road_ids" section as in
    design C2: the length within the buffer computed once in a `LATERAL`
    subquery, today's conditions kept, and D2's condition added (at least
    `:block_road_min_inside_length` inside the block, or at least
    `:block_road_min_band_share` of the road's length within the buffer).
  - Keep the column name, type, `ORDER BY`, GIN index and `ANALYZE` unchanged.
  - Comment the two conditions in the SQL.
  - Run `just lint-sql`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4_

- [x] 3. Start the low-stress search from low-stress roads only
  - [x] 3.1 In `block_verts.sql`, add the column
        `COALESCE(w.ft_seg_stress = 1 OR w.tf_seg_stress = 1, FALSE) AS low_stress`
        and describe it in the header comment. Leave the joins and the boundary
        filter unchanged.
    - _Requirements: 2.1, 2.4_
  - [x] 3.2 In `reachable_roads_low_stress_calc.sql`, restrict the super-source
        rows to `WHERE low_stress AND geoid20 = …` (design C4). Add a comment
        saying that the search starts only from the block's low-stress roads.
    - _Requirements: 2.1, 2.2_
  - [x] 3.3 Leave `reachable_roads_high_stress_calc.sql` unchanged; check that
        the new `low_stress` column doesn't affect it (it selects `vert_id` by
        name).
    - _Requirements: 2.3, 1.3_
  - [x] 3.4 Run `just lint-sql`.

- [x] 4. Low-stress flag in `connected_census_blocks.sql`
  - Replace the whole `WHERE` of the "set low_stress" `UPDATE` with the
    self-pair test or the detour ratio (design C5). This removes the shared-road
    shortcut and the zero-cost rule.
  - Leave the insert of the pairs unchanged.
  - Add a comment that two blocks sharing a low-stress road pass with a
    low-stress cost of 0, and that a block always connects to itself.
  - Run `just lint-sql`.
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 4.1, 4.2, 1.4_

- [x] 5. Checkpoint - code complete
  - `just ci` passes (lint, docs, tests, wheel check). Its recipes were run one
    by one, the linters on tracked files only, because `just ci` also lints
    ignored files under `results/` (`findings.md` §1.1). Each passed.
  - The diff touches only `compute.py`, the root `pyproject.toml` and the four
    SQL scripts above.
  - Commit on `issues/1353/low-stress-only-code`, which is stacked on the spec
    branch `issues/1353/low-stress-only` (pull request #1394).

- [x] 6. Check on real cities (Grace, in her terminal)
  - [x] 6.1 Start the database and check `DATABASE_URL` points to it (the
        repository's `.env` is read by `bna-bench`).
  - [x] 6.2 For each city, one `bna-bench run <branch> …` call with `--runs 1`
        (commands in design, Testing Strategy): Earlysville, VA (5124272), Kent
        Narrows, MD (2443725), Bend, OR (4105800), Pittsburgh, PA (4261000).
        Exit code 1 (`differs`) is expected; 2 fails the check.
    - _Requirements: 6.1_
  - [x] 6.3 Right after each call, before the next one, run the four check
        queries of the design against the database. Each must return 0. Done
        instead on each run's candidate exports, which hold the same tables: the
        database had been reset by then (`findings.md` §2.3).
    - _Requirements: 6.2, 6.3, 6.4, 1.4_
  - [x] 6.4 For Bend and Pittsburgh, compare the `overall_score` row of
        `neighborhood_overall_scores` in the baseline and candidate exports.
        They must be within 1.5 points.
    - _Requirements: 6.5_
  - [x] 6.5 Write down, for each city, the overall score of both refs, the
        number of low-stress pairs of both, and any failing check with its pairs
        and an explanation.
    - _Requirements: 6.6_
    - Results in `findings.md` §3: every check passed.

- [x] 7. Measure the run time on Bend (Grace, in her terminal)
  - Run `bna-bench run --runs 2 <branch> 'united states' bend oregon 4105800`,
    with `--lodes-year 2024` so that only the downloads need a network. Bend
    replaces Pittsburgh, where the 12 compute runs would take about 15 hours
    (design, Testing Strategy).
  - Keep the Mac awake and the lid open for the whole run (the spike lost a
    night to sleep, spike §5.8), for example with `caffeinate -i`.
  - Write down the report's timings for both refs, and quote the spike's
    Pittsburgh connectivity timing (spike §5.10) next to them.
  - _Requirements: 7.1_
  - Results in `findings.md` §3.

- [x] 8. Changelog and pull request
  - [x] 8.1 Add one entry under `## [Unreleased]` / `### Fixed` in
        `CHANGELOG.md` (design C6), with the pull request number once known.
    - _Requirements: 8.1_
  - [x] 8.2 Write the pull request description with the results of tasks 6.5 and
        7, and say that small towns' scores drop (spike §5.9).
    - _Requirements: 6.6, 7.2_

- [x] 9. Checkpoint - ready for review
  - `just ci` passes again after the CHANGELOG entry, checked recipe by recipe
    as in task 5.
  - Every check of task 6 passed, or each failure is explained in the pull
    request description.
  - The pull request is opened as a draft, stacked on #1394: against
    `issues/1353/low-stress-only`, or against `main` once #1394 has merged.

## Notes

- **Branch to check**: `<branch>` in tasks 6 and 7 is
  `issues/1353/low-stress-only-code`. It must contain the current `main`, or the
  comparison also shows `main`'s other changes (`findings.md` §2.1).
- **Order of the checks**: with one city and `--runs 1`, `bna-bench` analyses
  the baseline, then the candidate
  (`packages/bench/src/bna/bench/runner.py:221`), so the database holds the
  branch's tables when the call ends. The next call resets the database: run the
  queries in between.
- **Expect differences from the spike's numbers**: `bna-bench` reads fresh
  inputs, so scores and pair counts won't match spike §5.7–5.10 exactly. The
  checks are properties, not numbers (Requirement 6).
- **No database tests** are added; none exist for the SQL (decided in
  discovery).
- **Don't add a second road column**: the blocks' `road_ids` is read only by
  `block_verts.sql` and `connected_census_blocks.sql`. `access_trails.sql` and
  `features/paths.sql` read `neighborhood_paths.road_ids`, another table's
  column (design, Overview).
- **Pittsburgh takes long**: the acceptance run (task 6) takes about 75 minutes
  per ref, so the timed run (task 7) uses Bend instead.
