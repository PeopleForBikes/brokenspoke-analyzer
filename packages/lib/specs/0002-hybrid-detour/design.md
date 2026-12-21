# Design Document: Hybrid detour rule for low-stress connections

## Overview

The change is the spike's verdict (`spike.md` §6): a pair of two different
blocks connects at low stress when the low-stress route is at most 1.25 × the
shortest route **or** at most 250 m longer than it. Only the `WHERE` of the "set
low_stress" `UPDATE` in `connected_census_blocks.sql` changes. The routing
searches, the costs and the pairs written stay exactly as spec 0001 left them.

Both thresholds become named settings of a new `Detour` dataclass in
`compute.py`, next to `BlockRoad`, and reach the SQL as bind parameters, like
the `BlockRoad` settings do for `census_blocks.sql`. The 1.25 typed into the SQL
today disappears.

Four files change: `compute.py`, `connected_census_blocks.sql`, the root
`pyproject.toml` (lint placeholders) and `CHANGELOG.md`.

## Architecture

The connectivity step (`bna.lib.core.compute.connectivity()`) is unchanged
except for one call:

```text
build_network.sql → census_blocks.sql → block_verts.sql
  → reachable_roads_{high,low}_stress_calc.sql
  → connected_census_blocks.sql   ← new rule, new bind parameters
  → access_*.sql → score_*.sql    (unchanged; read low_stress)
```

The relabelling is cheap: the spike re-ran it with every later step in 3–50 s
per city, about 7 minutes in Pittsburgh (spike §4).

## Components and Interfaces

### C1. `Detour` settings (`packages/lib/src/bna/lib/core/compute.py`)

A new dataclass after `BlockRoad`, in the same style:

```python
@dataclasses.dataclass
class Detour:
    """Define how much longer a low-stress route may be than the shortest one."""

    # Maximum ratio of the low-stress cost to the shortest cost.
    max_ratio: float = 1.25
    # Otherwise, maximum extra length of the low-stress route, in meters.
    max_extra_length: int = 250
```

In `connectivity()`, create `detour = Detour()` with the other settings and add
two bind parameters to the `connected_census_blocks.sql` call
(`compute.py:348-352`):

```python
bind_params = {
    "detour_max_ratio": detour.max_ratio,
    "detour_max_extra_length": detour.max_extra_length,
    "nb_max_trip_distance": max_trip_distance,
    "nb_output_srid": output_srid,
}
```

No command-line option, no change to `connectivity()`'s signature (Requirement
2.4).

### C2. Low-stress flag (`connectivity/connected_census_blocks.sql`, "set low_stress")

Today (`connected_census_blocks.sql:57-64`):

```sql
UPDATE generated.neighborhood_connected_census_blocks
SET low_stress = TRUE
WHERE
    source_blockid20 = target_blockid20
    OR (
        low_stress_cost IS NOT NULL
        AND low_stress_cost::FLOAT <= 1.25 * high_stress_cost
    );
```

After:

```sql
UPDATE generated.neighborhood_connected_census_blocks
SET low_stress = TRUE
WHERE
    source_blockid20 = target_blockid20
    OR (
        low_stress_cost IS NOT NULL
        AND (
            low_stress_cost::FLOAT <= :detour_max_ratio * high_stress_cost
            OR low_stress_cost - high_stress_cost <= :detour_max_extra_length
        )
    );
```

- The comment above the `UPDATE` changes to describe the hybrid rule: a block
  always connects to itself; two other blocks connect at low stress when the
  low-stress route is at most `:detour_max_ratio` times the shortest one, or at
  most `:detour_max_extra_length` meters longer.
- The header's INPUTS comment lists the two new psql variables.
- `<=` on both sides includes both limits (Requirement 1.3).
- The insert of the pairs above it is unchanged, so the pairs and their costs
  are too (Requirement 1.5).

### C3. Lint placeholders (root `pyproject.toml`)

Add `detour_max_extra_length = 250` and `detour_max_ratio = 1.25` to
`[tool.sqlfluff.templater.placeholder]`, in alphabetical order (after
`default_speed`). They are lint values only, not runtime defaults.

### C4. CHANGELOG (`CHANGELOG.md`)

One entry under `## [Unreleased]` / `### Changed`, for example:

```md
- Two census blocks also connect at low stress when the low-stress route is at
  most 250 m longer than the shortest route, besides at most 25% longer. [#NNNN]
```

## Data Models

No schema change. `neighborhood_connected_census_blocks` keeps its columns;
`low_stress_cost` and `high_stress_cost` are `INT` meters, so the extra length
is an integer subtraction. Only the values of `low_stress` change, and only from
`FALSE` to `TRUE`.

## Correctness Properties

On every analysis, with the default settings:

1. **Hybrid rule, labelled ⇒ passes**: every pair of two different blocks marked
   `low_stress` has a non-null `low_stress_cost` with
   `low_stress_cost <= 1.25 × high_stress_cost` or
   `low_stress_cost − high_stress_cost <= 250` (Requirements 1.1, 1.2, 3.2).
2. **Hybrid rule, passes ⇒ labelled**: every pair of two different blocks whose
   costs pass the rule is marked `low_stress` (Requirements 1.1, 1.3, 3.3).
3. **No free connection** (spec 0001, property 1): a `low_stress` pair with a
   `low_stress_cost` of 0 is a self-pair or its two blocks share a low-stress
   block road (Requirement 3.4). A cost of 0 passes either way, so the rule
   can't break it; it is checked because it guards #1396's work.
4. **Self-pairs** (spec 0001, property 3): every self-pair is `low_stress`
   (Requirements 1.4, 3.5).
5. **Only labels change**: compared with the baseline on the same inputs, the
   pairs and both costs are identical, and `low_stress` only changes from
   `FALSE` to `TRUE` (Requirement 1.5). It follows that no score goes down
   (Requirement 3.6): the hybrid rule only adds low-stress pairs.

## Error Handling

No new error paths. A missing bind parameter already fails the SQL file run in
`dbcore.execute_sql_file`, as for the other settings. A null `high_stress_cost`
with a non-null `low_stress_cost` can't happen (the low-stress search uses a
subset of the shortest search's links, from a subset of its starting roads); if
it did, both comparisons would be null and the pair would stay `FALSE`, the safe
side.

## Integration

- **Stacked on spec 0001** (#1396): the rule assumes its pairs (no shared-road
  shortcut, self-pairs always low stress). The code branch
  `issues/1350/hybrid-detour-code` starts from the spec branch
  `issues/1350/hybrid-detour`, which is rebased onto the current
  `issues/1353/low-stress-only-code` first.
- **Unchanged readers**: the access and score scripts read `low_stress` as
  before; the exporter writes the same columns
  (`packages/lib/src/bna/lib/core/exporter.py:73`).
- **Known limit, not addressed**: route costs run from road midpoints, so the
  Royalton trail pairs still fail (learning
  `packages/lib/specs/learnings/logic-errors/road-midpoint-costs-skew-block-routes.md`).

## Testing Strategy

**Static checks**, run by `just ci`: `just lint-sql` (sqlfluff, using the new
placeholders), ruff and ty on `compute.py`, and the existing tests. As in spec
0001, run the recipes one by one on tracked files if `just ci` trips on ignored
files under `results/` (0001 `findings.md` §1.1).

**No database tests.** None exist for the SQL, and this feature adds none, as in
spec 0001.

**Quick check on a finished database** (optional, before the real runs): on a
copy of a database from an earlier analysis, call `connectivity()` and run the
property queries below (0001 `findings.md` §2.2).

**Acceptance on real cities** (Requirement 3). Grace runs this in her own
terminal: `bna-bench run` needs a database started by a person, and the sandbox
blocks Docker and the Census hosts. One city per call, `--runs 1`, against the
baseline branch:

```bash
B=issues/1353/low-stress-only-code   # or main once #1396 has merged
uv run bna-bench run --baseline $B issues/1350/hybrid-detour-code 'united states' sisters oregon 4167950
uv run bna-bench run --baseline $B issues/1350/hybrid-detour-code 'united states' bend oregon 4105800
uv run bna-bench run --baseline $B issues/1350/hybrid-detour-code 'united states' bellingham washington 5305280
uv run bna-bench run --baseline $B issues/1350/hybrid-detour-code 'united states' pittsburgh pennsylvania 4261000
```

- `--baseline` must be an ancestor of the branch
  (`packages/bench/src/bna/bench/main.py:237-239`), so rebase the code branch
  onto the current baseline before running (0001 `findings.md` §2.1).
- Both refs read the same prepared inputs, as the learning
  `specs/learnings/data-issues/compare-exports-only-on-identical-inputs.md`
  requires. `bna-bench` handles this itself.
- Exit code 1 (`differs`) is expected. Exit code 2 fails Requirement 3.1.
- Pittsburgh takes about 75 minutes per ref.

**Checks on the exports.** Each run folder keeps both refs' exports under
`<run>/<city>/{baseline,candidate}/`, so the checks don't depend on what the
database holds when they run (0001 `findings.md` §2.3). A short Python script,
kept outside the repository like 0001's `check_exports.py`, reads
`neighborhood_connected_census_blocks.csv`, `neighborhood_census_blocks.geojson`
(`road_ids`), `neighborhood_ways.geojson` (`ft_seg_stress`, `tf_seg_stress`) and
`neighborhood_overall_scores.csv`, and counts the violations of properties 1–5.
Each count must be 0. The same properties as queries, for a database that still
holds the branch's tables:

```sql
-- Property 1: labelled ⇒ passes (Requirement 3.2)
SELECT COUNT(*)
FROM neighborhood_connected_census_blocks
WHERE low_stress
  AND source_blockid20 <> target_blockid20
  AND NOT COALESCE(
      low_stress_cost::FLOAT <= 1.25 * high_stress_cost
      OR low_stress_cost - high_stress_cost <= 250, FALSE);

-- Property 2: passes ⇒ labelled (Requirement 3.3)
SELECT COUNT(*)
FROM neighborhood_connected_census_blocks
WHERE NOT low_stress
  AND source_blockid20 <> target_blockid20
  AND low_stress_cost IS NOT NULL
  AND (low_stress_cost::FLOAT <= 1.25 * high_stress_cost
       OR low_stress_cost - high_stress_cost <= 250);

-- Property 3: no free connection (Requirement 3.4), from spec 0001
SELECT COUNT(*)
FROM neighborhood_connected_census_blocks AS p
JOIN neighborhood_census_blocks AS s ON s.geoid20 = p.source_blockid20
JOIN neighborhood_census_blocks AS t ON t.geoid20 = p.target_blockid20
WHERE p.low_stress
  AND p.low_stress_cost = 0
  AND p.source_blockid20 <> p.target_blockid20
  AND NOT EXISTS (
      SELECT 1
      FROM neighborhood_ways AS w
      WHERE w.road_id = ANY(s.road_ids) AND w.road_id = ANY(t.road_ids)
        AND (w.ft_seg_stress = 1 OR w.tf_seg_stress = 1)
  );

-- Property 4: self-pairs (Requirement 3.5)
SELECT COUNT(*)
FROM neighborhood_connected_census_blocks
WHERE source_blockid20 = target_blockid20 AND NOT low_stress;
```

Property 5 compares the two refs, so it runs on the exports only: join the
baseline and candidate `neighborhood_connected_census_blocks.csv` on
(`source_blockid20`, `target_blockid20`); count pairs present in only one, pairs
whose costs differ, and pairs `low_stress` in the baseline but not in the
candidate. All three must be 0.

**Scores** (Requirements 3.6, 3.7): from the `score_id = 'overall_score'` row of
`neighborhood_overall_scores` (`score_normalized`) in both exports, the
candidate must be at least the baseline, and the gain within 1 point of the
spike's (Sisters +1.77, Bend +1.31, Bellingham +1.43, Pittsburgh +1.55). Any
failed check is written up, with the failing pairs or scores, before the pull
request is opened (Requirement 3.8).

## Deployment Considerations

- Scores rise by about 1 to 2 points in cities with a street grid; most small
  rural towns don't move (spike §5.2, §5.7). The next City Ratings batch should
  explain this; that is outside this feature.
- No migration and no configuration: the defaults are the agreed values.
- Spec 0001 must merge first, or be merged with it.

## Dependencies

None new. The checks use `bna-bench` (workspace member `bna-bench`) and a
PostGIS database started with `just compose-up`.
