# Implementation Plan: Footway crossings tagged only with `crossing=*`

## Overview

One SQL condition (design C1), checked first by `just ci`, then on real cities
with `bna-bench` and the export checks of the design. The bench runs need a
database started by a person: if it cannot be reached, stop after task 2 and
report, as task 3.1 says. The CHANGELOG entry needs the pull request number, so
it comes last.

Branch: `issues/1422/footway-crossing-tag`, from `main`.

## Tasks

- [ ] 1. Recognise tagged crossings
  - [ ] 1.1 In
        `packages/lib/src/bna/lib/scripts/sql/features/functional_class.sql`, in
        the `UPDATE` that sets `functional_class = 'path'` and `xwalk = 1`,
        replace `AND osm.footway IN ('crossing', 'traffic_island')` with the
        condition of design C1: that condition, or `osm.crossing` in the six
        listed crossing values, in parentheses. Leave the access condition, the
        `SET` clause and every other statement of the file unchanged.
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 2.1, 2.2, 2.3_
  - [ ] 1.2 Check the diff: it touches only this statement of
        `functional_class.sql` (and the spec folder).
    - _Requirements: 2.1, 2.2, 2.3_

- [ ] 2. Checkpoint - static checks
  - `just ci` passes (including `just lint-sql`; apply sqlfluff's layout if it
    reflows the value list).
  - Commit on `issues/1422/footway-crossing-tag`.

- [ ] 3. Check on real cities
  - [ ] 3.1 Run the database check of `CLAUDE.md` (the "Needs" command of
        `bna-bench`). If it fails, do not start the database or work around the
        sandbox: leave task 3 unchecked, go on with tasks 4.1 and 5 without the
        results, and report that Requirement 3 is not verified, with the bench
        commands of the design to run once the database is started.
  - [ ] 3.2 Run `bna-bench` against the merge base with `main` (commands in
        design, Testing Strategy): once on `integration/e2e-cities-XS.csv`, once
        on `integration/e2e-cities-S.csv`, then one call for Bend, OR (4105800)
        and one for Pittsburgh, PA (4261000). Exit code 1 (`differs`) or 0
        (`same`) is expected; read exit code 2 as `CLAUDE.md` says. Note each
        run folder.
    - _Requirements: 3.1_
  - [ ] 3.3 Write the export check script of the design (standard library only)
        in a temporary folder outside the repository and run it on each run
        folder with each city's
        `~/Library/Caches/bna-bench/inputs/default/<slug>/<slug>.clipped.osm`.
        The violation counts of properties 1-4 are each 0, and the added tagged
        crossing ways number at most 118 in Pittsburgh and at most 1 in Bend
        (property 5). Copy the script's full source, the command that ran it and
        its output into this folder's `findings.md`; do not add the script to
        `packages/`, `utils/` or the tests.
    - _Requirements: 1.1, 1.2, 3.2, 3.3, 3.4, 3.5_
  - [ ] 3.4 Write down in `findings.md`, for each city, both refs' overall
        scores (from `neighborhood_overall_scores.csv`), and the numbers of
        added tagged crossing ways, rescued ways and changed rows, plus any
        failing check with its rows and an explanation.
    - _Requirements: 3.6_

- [ ] 4. Changelog and pull request
  - [ ] 4.1 Add one entry under `## [Unreleased]` / `### Fixed` in
        `CHANGELOG.md` (design C2), with the pull request number once known.
    - _Requirements: 4.1_
  - [ ] 4.2 Write the draft pull request description, closing #1422, with the
        results of task 3.4.
    - _Requirements: 3.6_

- [ ] 5. Checkpoint - ready for review
  - `just ci` passes again after the CHANGELOG entry.
  - Commit, then give the user the push and `gh pr create --draft` commands
    (`CLAUDE.md`, "Committing and publishing").

## Notes

- No SQL unit tests exist in the repository, and this spec adds none: the bench
  and the export checks of task 3 are the tests of task 1 (design, Testing
  Strategy).
- Scores may rise or fall; Requirement 3 only asks for them to be reported.
