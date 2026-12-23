# Implementation Plan: Hybrid detour rule for low-stress connections

## Overview

Build in the order the connectivity step reads them: the settings, then the rule
in the SQL. `just ci` closes the code work. The checks on real cities need
Docker, the Census hosts and a few hours, so Grace runs them in her own terminal
after the code is committed. Their results go in the pull request description.

All SQL paths are under `packages/lib/src/bna/lib/scripts/sql/connectivity/`.

## Tasks

- [x] 1. Branch
  - #1396 (spec 0001's code), whose lines the rule changes, merged into `main`
    on 2026-12-22.
  - Create `issues/1350/hybrid-detour-code` from the spec branch
    `issues/1350/hybrid-detour` (pull request #1416), which sits on `main` after
    #1396. The spec's own files (`tasks.md`, `findings.md`) are only on that
    branch until #1416 merges, as with spec 0001 (#1396 on #1394).

- [x] 2. Settings for the detour rule
  - [x] 2.1 Add the `Detour` dataclass (`max_ratio: float = 1.25`,
        `max_extra_length: int = 250`, each with a one-line comment) after
        `BlockRoad` in `packages/lib/src/bna/lib/core/compute.py` (design C1).
    - _Requirements: 2.1, 2.4_
  - [x] 2.2 In `connectivity()` (same file), create `detour = Detour()` with the
        other settings, and pass `detour_max_ratio` and
        `detour_max_extra_length` in the bind parameters of
        `connected_census_blocks.sql`.
    - _Requirements: 2.2_
  - [x] 2.3 Add the lint placeholders `detour_max_extra_length = 250` and
        `detour_max_ratio = 1.25` to `[tool.sqlfluff.templater.placeholder]` in
        the root `pyproject.toml`, after `default_speed`.
    - _Requirements: 2.3_

- [x] 3. Hybrid rule in `connected_census_blocks.sql`
  - Replace the detour test in the `WHERE` of the "set low_stress" `UPDATE` with
    the ratio **or** the extra length, both from bind parameters (design C2).
    Keep the self-pair test and the `IS NOT NULL` test.
  - Update the comment above the `UPDATE`, and list the two new psql variables
    in the header's INPUTS comment.
  - Leave the insert of the pairs unchanged.
  - Run `just lint-sql`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5_

- [x] 4. Checkpoint - code complete
  - `just ci` passes (lint, docs, tests, wheel check); if it trips on ignored
    files under `results/`, run its recipes one by one on tracked files (0001
    `findings.md` §1.1).
  - The diff touches only `compute.py`, the root `pyproject.toml` and
    `connected_census_blocks.sql`.
  - Optional: run the connectivity step on a copy of a finished database and the
    property queries of the design (0001 `findings.md` §2.2).
  - Commit on `issues/1350/hybrid-detour-code`.

- [x] 5. Check on real cities (Grace, in her terminal)
  - [x] 5.1 Start the database and check that `DATABASE_URL` points to it (the
        repository's `.env` is read by `bna-bench`).
  - [x] 5.2 Run `bna-bench` against the merge base with `main` (commands in
        design, Testing Strategy): once on `integration/e2e-cities-XS.csv` and
        once on `integration/e2e-cities-S.csv`, then one call per spike city:
        Sisters, OR (4167950), Bend, OR (4105800), Bellingham, WA (5305280),
        Pittsburgh, PA (4261000). Exit code 1 (`differs`) or 0 (`same`) is
        expected; a failed candidate analysis fails the check.
    - _Requirements: 3.1_
  - [x] 5.3 Run the export checks of the design on each run folder: properties
        1–5, each count 0.
    - _Requirements: 3.2, 3.3, 3.4, 3.5, 1.5_
  - [x] 5.4 Compare the overall scores of both refs: the candidate is at least
        the baseline in every city, and in the spike cities its gain is within 1
        point of the spike's.
    - _Requirements: 3.6, 3.7_
  - [x] 5.5 Write down, for each city, both refs' overall scores and low-stress
        pair counts, and any failing check with its pairs and an explanation.
    - _Requirements: 3.8_
  - Results (2026-12-22, baseline 8e27a6e): all 15 cities pass every check; see
    `findings.md` §3.1. San Juan's first run failed in `bna prepare` on a
    corrupt cached OSM file and passed once it was downloaded again (§2.2).

- [ ] 6. Changelog and pull request
  - [ ] 6.1 Add one entry under `## [Unreleased]` / `### Changed` in
        `CHANGELOG.md` (design C4), with the pull request number once known.
    - _Requirements: 4.1_
  - [ ] 6.2 Write the pull request description with the results of task 5.5, and
        say that cities' scores rise by about 1 to 2 points.
    - _Requirements: 3.8_

- [ ] 7. Checkpoint - ready for review
  - `just ci` passes again after the CHANGELOG entry.
  - Every check of task 5 passed, or each failure is explained in the pull
    request description.
  - The pull request is opened as a draft against `main`: #1416 merged on
    2026-12-23 and the code commits were replayed onto it.

## Notes

- **Baseline**: the merge base of `main` and the code branch, as in the
  `bna-bench` acceptance check of `CLAUDE.md`. It is always an ancestor of the
  branch, which `bna-bench` requires
  (`packages/bench/src/bna/bench/trees.py:103`), so the branch needs no rebase
  when `main` moves on.
- **The acceptance check says `DIFFERS`**: it passes only when every file is
  `SAME`, but this feature changes labels and scores on purpose. Properties 1–5
  and the score checks decide instead (requirements, Requirement 3).
- **Check the exports, not the database**: a `bna-bench` run leaves only the
  last analysed ref's tables in the database (0001 `findings.md` §2.3).
- **Expect differences from the spike's numbers**: `bna-bench` reads fresh
  inputs, so scores and pair counts won't match spike §5.7 exactly. Hence the
  1-point margin (Requirement 3.7).
- **No database tests** are added; none exist for the SQL.
- **Royalton's trail pairs still fail**: that comes from road-midpoint costs, a
  separate problem (learning
  `packages/lib/specs/learnings/logic-errors/road-midpoint-costs-skew-block-routes.md`).
- **Pittsburgh takes long**: about 75 minutes per ref, so about 2.5 hours.
