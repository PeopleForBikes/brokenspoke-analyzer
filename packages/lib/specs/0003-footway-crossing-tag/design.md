# Design Document: Footway crossings tagged only with `crossing=*`

## Overview

The fix is one condition in one SQL statement. The `UPDATE` of
`packages/lib/src/bna/lib/scripts/sql/features/functional_class.sql` that marks
crossings (`functional_class = 'path'`, `xwalk = 1`) matches today only footways
with `footway` set to `crossing` or `traffic_island`. It will also match
footways whose `crossing` tag is a listed crossing value. Nothing else in the
pipeline changes: the `crossing` tag is already imported, and the rules that
read `xwalk` already leave crossings out of the mileage and of the bike
infrastructure.

The change is checked with `bna-bench` on real cities. A short script, whose
source is recorded in this folder's `findings.md`, checks that the exports
differ only as Requirement 3 allows. The design also says what to do when the
database cannot be reached.

## Architecture

`bna.lib.core.compute` runs `one_way.sql`, `width_ft.sql`, then
`functional_class.sql` (`packages/lib/src/bna/lib/core/compute.py:58`). In
`functional_class.sql`, the statements that matter here run in this order:

1. Reset every `functional_class` to `NULL`.
2. Class rules for roads, tracks, cycleways and paths.
3. **Crossings** (lines 67-83): `functional_class = 'path'`, `xwalk = 1`. This
   is the statement that changes.
4. **Ordinary footways** (lines 85-103): `functional_class = 'path'` for
   `bicycle=designated`, or `bicycle=yes`/`permissive` and `width_ft >= 8`. It
   sets only `functional_class`, so it keeps an `xwalk = 1` set by step 3.
5. Service roads, golf paths, pedestrian streets.
6. Delete the segments whose `functional_class` is still `NULL`.
7. Delete unconnected segments: those that touch no other segment at either end
   ("remove orphans"), then the intersections no segment uses.

Every crossing the fix adds goes through steps 6 and 7 like any other path. A
segment that step 7 deleted before can survive now, if a new crossing touches
one of its ends: this is a rescued way.

## Components and Interfaces

### C1. Crossing rule (`features/functional_class.sql`, step 3)

Today's condition:

```sql
    AND osm.highway = 'footway'
    AND osm.footway IN ('crossing', 'traffic_island')
```

becomes:

```sql
    AND osm.highway = 'footway'
    AND (
        osm.footway IN ('crossing', 'traffic_island')
        OR osm.crossing IN (
            'marked',
            'unmarked',
            'uncontrolled',
            'zebra',
            'traffic_signals',
            'pedestrian_signals'
        )
    )
```

The access condition and the `SET` clause stay as they are. The value list is
written in the statement, like every other tag list of the file: no setting, no
lookup table. The SQL must pass `just lint-sql`; sqlfluff may reflow the list.

### C2. CHANGELOG (`CHANGELOG.md`)

One entry under `## [Unreleased]` / `### Fixed`, in the style of the existing
entries, for example: "Kept the footways tagged as road crossings with
`crossing=*` but no `footway=crossing`. [#NNNN]", with the pull request number
once it is known.

## Data Models

No schema change.

- `received.neighborhood_osm_full_line.crossing` already exists: `pfb.style`
  imports the `crossing` tag of nodes and ways (line 91), and `signalized.sql`,
  `rrfb.sql` and `island.sql` already read it on nodes.
- `neighborhood_ways.xwalk` (`prepare_tables.sql:76`, `INT`) is `1` for
  crossings and `NULL` otherwise. It is read by `calculate_mileage.sql:46` and
  `bike_infra.sql:969`, which count only paths with `xwalk IS NULL`.

## Correctness Properties

For a city, with the baseline and the candidate run on the same inputs, rows
matched by `road_id`. Both refs import the same inputs with the same code, so a
way has the same `road_id` in both.

1. **Tagged crossings are crossings.** Every candidate segment of a tagged
   crossing has `functional_class = 'path'` and `xwalk = 1` (Requirement 1.1,
   1.2).
2. **Added rows.** Every row only the candidate has is a segment of a tagged
   crossing, or of a rescued way: a way that touches, at one of its ends
   (`intersection_from` or `intersection_to`), a tagged crossing segment that
   only the candidate has (Requirement 3.2). A rescued way always touches a new
   crossing: the baseline deleted it because it touched nothing, and two rescued
   ways cannot touch each other, or the baseline would have kept both.
3. **Changed rows.** A row both refs have differs only in `xwalk` (`NULL` in the
   baseline, `1` in the candidate), and it is a segment of a tagged crossing
   with `functional_class = 'path'` in both (Requirement 1.2, 3.3).
4. **No row lost.** Every baseline row is in the candidate (Requirement 3.4).
   The fix only adds ways and marks some as crossings, and adding a way can only
   give other ways a neighbor.
5. **Bound.** The distinct `osm_id`s of added tagged crossings number at most
   118 in Pittsburgh and 1 in Bend (Requirement 3.5).

Other files, such as scores and connectivity, may differ: new crossings change
both the low-stress routes and the shortest routes, so the overall score may
rise or fall. Requirement 3 only asks for these numbers to be reported.

## Error Handling

Nothing new. The statement runs in the same transaction and with the same
failure behavior as the rest of `functional_class.sql`. A way without a
`crossing` tag has `crossing IS NULL`, which `IN` does not match, so it keeps
today's behavior (Requirement 1.4).

## Integration

- Requirement 2 holds by construction: the only change is an extra `OR` on
  footways, inside a statement that requires `highway = 'footway'`. Crossing
  footways match the first branch as before, whatever their `crossing` value.
- Stress: `stress_path.sql` gives every path stress 1, crossings included, as
  today. The stress of crossing the road stays with the intersection.
- PBL detection (spec `specs/0004-pbl-refinement/`) considers only cycleways and
  paved `highway=path` ways, and skips `xwalk = 1`, so it is not affected.
- Spec 0002 (`packages/lib/specs/0002-hybrid-detour/`) is on `main`; the detour
  rule reads the network this step builds, so the bench numbers include its
  effect on both refs.

## Testing Strategy

The repository has no SQL unit tests (`packages/lib/tests/test_scripts.py` only
checks that the scripts resolve), and this spec adds none. The checks are:

**Static.** `just ci` (lint, including `just lint-sql`, docs, tests and wheels).

**Acceptance on real cities** (Requirement 3). `bna-bench run` needs a database
started by a person (`just compose-up`), since the nono sandbox blocks Docker.
First run the database check of `CLAUDE.md` (the "Needs" command of
`bna-bench`):

- If it succeeds, run the commands below and the export checks.
- If it fails, do not try to start the database or work around the sandbox.
  Commit the change once `just ci` passes, leaves task 3 unchecked, and reports
  that Requirement 3 is not yet verified, with the commands below to run once
  the database is started.

The commands follow the `bna-bench` acceptance check of `CLAUDE.md`: the
baseline is the merge base of `main` and the branch, and every command reads the
`.env` of the main checkout. First the acceptance cities (about 30 minutes):

```bash
branch=issues/1422/footway-crossing-tag
base="$(git merge-base main "$branch")"
env_file="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")/.env"
uv run --env-file "$env_file" bna-bench run "$branch" --baseline "$base" \
  --cities integration/e2e-cities-XS.csv --format markdown
uv run --env-file "$env_file" bna-bench run "$branch" --baseline "$base" \
  --cities integration/e2e-cities-S.csv --format markdown
```

Then the two cities of the issue, one per call, in the same shell (Pittsburgh
takes about 75 minutes per ref):

```bash
uv run --env-file "$env_file" bna-bench run "$branch" --baseline "$base" 'united states' bend oregon 4105800
uv run --env-file "$env_file" bna-bench run "$branch" --baseline "$base" 'united states' pittsburgh pennsylvania 4261000
```

- Exit code 1 (`differs`) is expected where a city has tagged crossings, and 0
  (`same`) where it has none. Exit code 2 is read as `CLAUDE.md` says: a failed
  candidate analysis fails Requirement 3.1, once `candidate.log` rules out a
  lost connection.
- Both refs read the same prepared inputs, as
  `specs/learnings/data-issues/compare-exports-only-on-identical-inputs.md`
  requires. `bna-bench` handles this itself.

**Checks on the exports** (properties 1-5). A short Python script using only the
standard library. It is written and run outside the repository (in a temporary
folder), then its full source, the command that ran it and its output are copied
into this folder's `findings.md` (written by `pfb-spec-implement`). It is
documentation of the check, so that a reviewer can read it and rerun it: it is
not added to `packages/`, `utils/` or the test suite. What it does:

- Inputs: a run folder, and for each city the clipped OSM extract that
  `bna-bench` prepared,
  `~/Library/Caches/bna-bench/inputs/default/<slug>/<slug>.clipped.osm`.
- From the extract (`xml.etree.ElementTree.iterparse`), the ids of the ways
  tagged `highway=footway` with a listed `crossing` value.
- From `<run>/<city>/{baseline,candidate}/neighborhood_ways.geojson`, the rows
  of both refs by `road_id`, with `osm_id`, `functional_class`, `xwalk`,
  `intersection_from` and `intersection_to`.
- It counts the violations of properties 1-4, each of which must be 0, and
  prints, per city, the number of added tagged crossing ways (distinct
  `osm_id`), of rescued ways and of changed rows, for property 5 and Requirement
  3.6.

The overall scores of both refs come from each side's
`neighborhood_overall_scores.csv` in the run folder.

## Deployment Considerations

- Scores move only in cities that have tagged crossings, by an amount the pull
  request reports (Requirement 3.6). The path mileage may drop slightly where a
  tagged crossing was already kept as a path.
- No new setting, option, dependency or data download. Reruns of a city on the
  same inputs give the same exports.

## Dependencies

None new. `bna-bench` (in the workspace) runs the acceptance check, and the
check script uses only the Python standard library.
