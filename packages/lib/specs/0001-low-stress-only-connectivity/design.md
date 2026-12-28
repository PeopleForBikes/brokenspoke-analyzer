# Design Document: Connect census blocks only through a low-stress route

## Overview

The change is candidate D2 of the spike (`spike.md` §4, §5.7, §6). Four SQL
scripts of the connectivity step change, plus the `BlockRoad` settings that feed
one of them. The pipeline, the tables, their columns and the exports keep their
shape. Only the contents of `neighborhood_census_blocks.road_ids` and the
`low_stress` flags of `neighborhood_connected_census_blocks` change, and with
them the access and overall scores.

Two decisions taken during discovery simplify the spike's version of D2:

- **No second road column.** The spike kept `road_ids` and added a second list,
  thinking `access_trails.sql` and `features/paths.sql` read the blocks'
  `road_ids`. They read `neighborhood_paths.road_ids`, another table's column.
  The blocks' `road_ids` is read only by `block_verts.sql` and
  `connected_census_blocks.sql`, which D2 changes anyway. So the stricter rule
  builds `road_ids` itself. Both searches then share the same list, which is
  exactly D2.
- **A block with no road has no pairs.** Nothing special-cases it: with an empty
  `road_ids`, the block gets no starting vertex and matches no target road, so
  it gets no pair at all, self-pair included. Anything in such a block (people,
  jobs, destinations) leaves both the low-stress count and the total.

Verification uses `bna-bench run` on four real cities and a few check queries.
The repository has no tests that run SQL against a database, and this feature
does not add any.

## Architecture

`bna.lib.core.compute.connectivity()`
(`packages/lib/src/bna/lib/core/compute.py:261`) runs the connectivity scripts
in this order. Changed steps are marked **(changed)**:

```text
build_network.sql
census_blocks.sql                     (changed)  road_ids: stricter rule
block_verts.sql                       (changed)  + low_stress flag per vertex
reachable_roads_high_stress_*.sql                unchanged: starts from all block roads
reachable_roads_low_stress_calc.sql   (changed)  starts from low-stress block roads only
connected_census_blocks.sql           (changed)  low_stress = self-pair OR detour ratio
access_*.sql, category/overall scores            unchanged: read low_stress
```

All the scripts live in `packages/lib/src/bna/lib/scripts/sql/connectivity/`.

## Components and Interfaces

### C1. `BlockRoad` settings (`packages/lib/src/bna/lib/core/compute.py`)

Two new fields on the `BlockRoad` dataclass (line 228), next to `buffer` and
`min_length`:

```python
@dataclasses.dataclass
class BlockRoad:
    """Define the Block Road items."""

    # Buffer distance to find roads associated with a block.
    buffer: int = 15
    # Minimum length road must overlap with block buffer to be associated .
    min_length: int = 30
    # Minimum length of a road inside the block for it to count as the block's.
    min_inside_length: int = 1
    # Otherwise, minimum share of the road's length within the buffer.
    min_band_share: float = 0.5
```

`connectivity()` passes them to `census_blocks.sql` with the existing ones (line
291):

```python
bind_params = {
    "block_road_buffer": block_road.buffer,
    "block_road_min_length": block_road.min_length,
    "block_road_min_inside_length": block_road.min_inside_length,
    "block_road_min_band_share": block_road.min_band_share,
    "nb_output_srid": output_srid,
}
```

The root `pyproject.toml` gets the matching lint placeholders under
`[tool.sqlfluff.templater.placeholder]`, next to `block_road_buffer` and
`block_road_min_length` (line 184):

```toml
block_road_min_inside_length = 1
block_road_min_band_share = 0.5
```

They are lint values only, not runtime defaults (`CLAUDE.md`).

### C2. Block roads (`connectivity/census_blocks.sql`, "add road_ids")

The `UPDATE … SET road_ids` (line 143) keeps its current conditions and adds
D2's condition. The length within the buffer is computed once per road in a
`LATERAL` subquery, since both the existing and the new condition use it:

```sql
UPDATE neighborhood_census_blocks
SET road_ids = array((
    SELECT ways.road_id
    FROM neighborhood_ways AS ways
    CROSS JOIN LATERAL (
        SELECT
            ST_Length(
                ST_Intersection(
                    neighborhood_census_blocks.tmp_geom_buffer, ways.geom
                )
            ) AS band_length
    ) AS band
    WHERE
        ST_Intersects(neighborhood_census_blocks.tmp_geom_buffer, ways.geom)
        -- Existing rule: the whole road, or enough of it, lies in the buffer.
        AND (
            ST_Contains(neighborhood_census_blocks.tmp_geom_buffer, ways.geom)
            OR band.band_length > :block_road_min_length
        )
        -- D2: the road enters the block, or lies mostly along it.
        AND (
            ST_Length(
                ST_Intersection(
                    ST_CollectionExtract(
                        ST_MakeValid(neighborhood_census_blocks.geom), 3
                    ),
                    ways.geom
                )
            ) >= :block_road_min_inside_length
            OR band.band_length
            >= :block_road_min_band_share * ST_Length(ways.geom)
        )
    ORDER BY ways.road_id
));
```

- Geometries are in the output SRID, a UTM zone (`bna.lib.utils.get_srid`), so
  lengths are in meters.
- `ST_MakeValid` wraps the block polygon because it is the first overlay on the
  raw block shape: the buffer's overlay always gets a valid polygon from
  `ST_Buffer`, but nothing repairs block polygons, and an invalid one would make
  `ST_Intersection` raise a GEOS error that stops the compute step.
  `ST_CollectionExtract(…, 3)` keeps only the polygon parts of the result:
  `ST_MakeValid` keeps a part that collapsed to zero width (a spike) as a line,
  and a road lying on it would count as inside the block (8 m for an 8 m spike,
  tested on PostGIS 3.6 with GEOS 3.13.1). A valid polygon comes back unchanged
  (both added after review of PR #1396).
- `ST_Intersection(block, road)` includes the parts of a road that run exactly
  on the block's outline. Such a road counts as inside, which is the intent: it
  belongs to the block.
- A road that the existing rule keeps through `ST_Contains` lies wholly in the
  buffer, so its band share is 1 and it always passes D2. The second `AND` only
  removes roads that the 30 m rule let in.
- Exact SQL formatting follows `just lint-sql`.

### C3. Starting vertices (`connectivity/block_verts.sql`)

The transient seed table gains a flag saying whether the vertex's road is a
low-stress road (spike §4, candidate A):

```sql
CREATE TABLE generated.neighborhood_block_verts AS
SELECT
    cb.geoid20,
    v.vert_id,
    COALESCE(w.ft_seg_stress = 1 OR w.tf_seg_stress = 1, FALSE) AS low_stress
FROM neighborhood_census_blocks AS cb
…  -- joins and boundary filter unchanged
```

The header comment says what the flag is for. The boundary filter stays as it is
(Requirement 2.4).

### C4. Low-stress search (`connectivity/reachable_roads_low_stress_calc.sql`)

The super-source only links to the block's low-stress starting vertices:

```sql
            SELECT -row_number() OVER () AS id, -1 AS source, vert_id AS target, 0 AS cost
            FROM   generated.neighborhood_block_verts
            WHERE  low_stress AND geoid20 = ''' || cb.geoid20 || '''',
```

The links stay limited to `link_stress = 1`. For a block with no low-stress
road, the inner query gives the super-source no edge and `pgr_drivingDistance`
returns no row. The spike ran this case in every small town (§5.1, §5.9) without
error.

`reachable_roads_high_stress_calc.sql` does not change: the shortest-route
search still starts from all the block's roads (Requirement 2.3).

### C5. Low-stress flag (`connectivity/connected_census_blocks.sql`, "set low_stress")

The whole `WHERE` of the `UPDATE` (lines 56–72) becomes:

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

- The shared-road shortcut (`source.road_ids && target.road_ids`) and the
  zero-cost rule (`COALESCE(high_stress_cost, 0) = 0`) are removed.
- When two blocks share a low-stress road, the low-stress search reaches it at
  cost 0, so `low_stress_cost = 0` and the pair passes. No special case is
  needed for it.
- A null `high_stress_cost` makes the comparison null, so the pair is not
  marked. That case doesn't occur anyway (Correctness Property 4).
- The insert of the pairs (lines 18–51) does not change. It still writes a pair
  when either search reaches one of the target's roads, which is why a block
  with an empty `road_ids` gets no pair (Requirement 1.4).

### C6. CHANGELOG (`CHANGELOG.md`)

One entry under `## [Unreleased]` / `### Fixed`, for example:

```markdown
- Connected census blocks at low stress only through a low-stress route, from
  the roads that belong to each block. [#<PR>]
```

## Data Models

No schema change.

| Table                                  | Change                                                                                                |
| -------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `neighborhood_census_blocks.road_ids`  | Same type (`INTEGER[]`), same name, same export. Holds the same or fewer roads.                       |
| `generated.neighborhood_block_verts`   | Transient (dropped after the searches). Gains `low_stress BOOLEAN`.                                   |
| `neighborhood_connected_census_blocks` | Same columns. Fewer pairs are `low_stress`; some pairs appear or disappear as the block roads change. |

## Correctness Properties

These hold after the connectivity step on any city:

1. **No free connection.** Every pair with `low_stress` and
   `low_stress_cost = 0` is a self-pair, or its two blocks share a low-stress
   road in `road_ids`.
2. **The detour ratio.** Every `low_stress` pair of two different blocks has a
   non-null `low_stress_cost` of at most 1.25 × `high_stress_cost`.
3. **Self-pairs.** Every self-pair in the table is `low_stress`.
4. **The low-stress search never does better than the shortest-route search.**
   The shortest-route search starts from a superset of the roads and uses a
   superset of the links, so where `low_stress_cost` is not null,
   `high_stress_cost` is not null and at most `low_stress_cost`.
5. **Roads only get stricter.** Each block's `road_ids` is a subset of what the
   existing rule alone would give.
6. **No road, no pair.** A block with an empty `road_ids` appears in no pair, as
   source or target.

Properties 1–3 and 6 are the checks of Requirements 6 and 1.4 (see Testing
Strategy).

## Error Handling

No new error path. The scripts run through `dbcore.execute_sql_file`, as today,
and a SQL error stops the connectivity step with the database's message. The new
settings are constants with defaults, not user input, so they get no validation.

## Integration

- **Access scores** (`access_*.sql`) read `low_stress` and count destinations in
  all pairs and in the low-stress pairs. They don't change, but their results
  do: fewer low-stress pairs lower the numerators, and pairs that appear or
  disappear move the denominators (spike §5.7, "How D2 moves the denominators").
- **`access_trails.sql`** reads `neighborhood_paths.road_ids` and the
  reachable-roads tables. The low-stress reachable roads change through C4; the
  paths' `road_ids` does not.
- **`reachable_blocks`** (end of `connected_census_blocks.sql`) still counts the
  pairs per source block. It drops for blocks that lost roads.
- **`bna-bench`**: `packages/bench/src/bna/bench/rules.py` already treats
  `road_ids` as a set column. It needs no change.
- **Exports** keep the same files and columns.
- **Known pre-existing limit**: `census_blocks.sql:114` adds `reachable_blocks`
  without dropping it first, so the connectivity step can't run twice on one
  database (spike §4). Not changed here; `bna-bench` resets the database before
  each analysis.

### Blocks with no road

A block with an empty `road_ids` already gets no pair on `main`. D2 only adds a
few such blocks: in the 14 cities checked during discovery, one in Bend (3
people) and one each in Lakeside and Combine (no people). Like the existing
ones, a block with no road gets blank category scores and an `overall_score`
of 0. Its residents count as 0 in the People and Employment scores, whose totals
use the whole city population, and are left out of the other categories.

Most of the existing ones are private-road communities or blocks served only by
untagged service roads (Odessa: 1,505 of 8,080 residents; Bend: 2,798). Changing
how they count is out of scope. It is recorded as the idea "Blocks served only
by private or service roads" on the BNA Roadmap board.

### Royalton map checks (closed, 2026-12-15)

The spike left two Royalton, KY pairs to check on the map (spike §5.7, §7): 2036
→ 2022 and 1011 → 1007. It said the source block lost the starting road of its
only low-stress route, and that the reverse direction still connected. Both
statements are wrong. Recomputed on the spike's `royalton` database (read-only
queries; `pgr_dijkstraCost` on the network, with the start and target roads of
each version):

| Pair        |  `main`: low-stress / shortest | D2: low-stress / shortest | Reverse, both versions |
| ----------- | -----------------------------: | ------------------------: | ---------------------- |
| 1011 → 1007 |     485 m / 484 m (low stress) |              none / 484 m | no low-stress route    |
| 2036 → 2022 | 2,406 m / 2,302 m (low stress) |            none / 2,302 m | no low-stress route    |

- The **target** block lost its arrival road, not the source its start. On
  `main`, each route arrived on a Dawkins Line Rail Trail piece that lies
  outside the city and only runs past the target block's edge: road 196 (OSM way
  407514232, 0 m inside 1007, 156 of 939 m within 15 m) and road 638 (way
  682922494, 0 m inside 2022, 418 of 1,096 m within 15 m). D2 drops both from
  the target's roads (Requirement 1.1). All the other roads of 1007 are high
  stress; 2022's other trail pieces lie about 4 km away at its southern end,
  with no low-stress route to them.
- The reverse directions never connected: 1007 has no low-stress road in the
  city to start from, and 2022's low-stress search doesn't reach 2036's trail.
- The city boundary rule (starting roads must touch the boundary) plays no part:
  it applies only to starting roads.
- **Map check (Grace, 2026-12-15)**: reaching the trail from 1007 means crossing
  Gun Creek Road, and from 2022 also crossing a high-stress road. D2 is right in
  both cases. 2036 has no residents, so its pair doesn't affect Royalton's
  score.

## Testing Strategy

**Static checks**, run by `just ci`: `just lint-sql` (sqlfluff, using the new
placeholders), ruff and ty on `compute.py`, and the existing tests.

**No database tests.** None exist for the SQL, and this feature adds none
(decided in discovery).

**Acceptance on real cities** (Requirement 6). Grace runs this in her own
terminal: `bna-bench run` needs a database started by a person, and the sandbox
blocks Docker and the Census hosts. One city per `bna-bench` call, with
`--runs 1`:

```bash
uv run bna-bench run <branch> 'united states' earlysville virginia 5124272
uv run bna-bench run <branch> 'united states' 'kent narrows' maryland 2443725
uv run bna-bench run <branch> 'united states' bend oregon 4105800
uv run bna-bench run <branch> 'united states' pittsburgh pennsylvania 4261000
```

- Both refs read the same prepared inputs, as the learning
  `specs/learnings/data-issues/compare-exports-only-on-identical-inputs.md`
  requires. `bna-bench` handles this itself.
- Exit code 1 (`differs`) is expected. Exit code 2 fails Requirement 6.1.
- With one city and `--runs 1`, `bna-bench` analyses the baseline and then the
  candidate (`packages/bench/src/bna/bench/runner.py:221`). So after each call,
  the database holds the branch's tables. Run these queries on it right away,
  before the next call resets the database. Each must return 0:

```sql
-- Property 1: no free connection (Requirement 6.2)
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

-- Property 2: detour ratio (Requirement 6.3)
SELECT COUNT(*)
FROM neighborhood_connected_census_blocks
WHERE low_stress
  AND source_blockid20 <> target_blockid20
  AND (low_stress_cost IS NULL
       OR low_stress_cost::FLOAT > 1.25 * high_stress_cost);

-- Property 3: self-pairs (Requirement 6.4)
SELECT COUNT(*)
FROM neighborhood_connected_census_blocks
WHERE source_blockid20 = target_blockid20 AND NOT low_stress;

-- Property 6: no road, no pair (Requirement 1.4)
SELECT COUNT(*)
FROM neighborhood_connected_census_blocks AS p
JOIN neighborhood_census_blocks AS b
  ON b.geoid20 IN (p.source_blockid20, p.target_blockid20)
WHERE cardinality(b.road_ids) = 0;
```

- **Control cities** (Requirement 6.5): compare the row with
  `score_id = 'overall_score'` of `neighborhood_overall_scores` (its
  `score_normalized`) in the baseline and candidate exports `bna-bench` reports.
  For Bend and Pittsburgh, the two must be within 1.5 points.
- The spike's numbers are a reference for reading the results, not an expected
  value. Any failed check is written up, with the failing pairs, before the pull
  request is opened (Requirement 6.6).

**Run time** (Requirement 7): one timed `bna-bench` call on Bend, after the
acceptance runs:

```bash
uv run bna-bench run --runs 2 <branch> 'united states' bend oregon 4105800
```

`--runs` must be at least 2 to time, since 1 only compares. This times the
compute step for both refs, in both orders, after a warm-up: 12 compute runs,
each after an untimed import. Pittsburgh was planned first, but one analysis
takes about 75 minutes there, so the timed run would take about 15 hours (Grace,
2026-12-16). The change only touches the connectivity step, and the spike's
timing of that step on Pittsburgh (spike §5.10) gives the large-city figure. The
report goes in the pull request description.

## Deployment Considerations

- No new environment variable, configuration, migration or dependency.
- Scores drop, sharply in small towns whose roads are almost all high stress
  (spike §5.9: 21 to 53 points). The next City Ratings batch carries the change;
  explaining it outside the CHANGELOG is out of scope.
- The pull request is a draft, stacked on the spec's pull request (#1394). It
  targets `main` once #1394 has merged.

## Dependencies

None new. The SQL uses PostGIS functions already in use (`ST_Length`,
`ST_Intersection`, `ST_Contains`, `ST_Intersects`) and pgRouting's
`pgr_drivingDistance`, as today. The spike ran on PostgreSQL 18.1, PostGIS 3.6.1
and pgRouting 4.0.0, the project's Docker Compose database.
