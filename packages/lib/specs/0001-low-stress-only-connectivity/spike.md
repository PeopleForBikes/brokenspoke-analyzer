# Spike: Connect census blocks only through a real low-stress route

## Status

**Go** (Grace, 2026-12-14): build candidate D2 (§6). It removes every free
connection in all 15 cities tested and moves both control cities by under 1
point.

## 1. Intent

Issue
[#1353](https://github.com/PeopleForBikes/brokenspoke-analyzer/issues/1353): two
census blocks that share a street count as connected by low stress, even when
that street is high stress. Small cities where every road is high stress can
then score in the 90s. This spike answers one question: **if blocks may connect
only through an actual low-stress route, starting only from their low-stress
streets, do the free connections go away, while a city with a real low-stress
network barely changes?** The answer decides whether the fix gets a
specification (`pfb-spec-new` in this folder) and a pull request.

**Constraints that shaped scope**:

- The fix stays in SQL on `main` (features and fixes stay in SQL until the
  Python migration of 5.0).
- The block boundaries and the blocks' `road_ids` (roads within 15 m and at
  least 30 m along the block, `scripts/sql/connectivity/census_blocks.sql:144`)
  do not change. Only how routing starts from them and how a pair is judged low
  stress change.
- The 1.25 detour ratio is out of scope. Issue #1350 (hybrid detour rule)
  handles it.

**Success bar** (agreed with Grace on 2026-12-11):

1. **No free connections**: every pair marked `low_stress` has a low-stress
   route. No pair is connected only because the two blocks share a road, or
   because the shortest route costs 0 while the shared road is high stress.
2. **Control barely moves**: Odessa, FL and Bend, OR, which have real low-stress
   networks, change only a little, and every change can be explained.

Large drops in the small towns' scores are expected, but they are not part of
the bar.

## 2. Current Baseline

Three rules let blocks that share a street connect at low stress:

1. **Free start**: each block's routing search starts at cost 0 from the
   vertices of **all** its `road_ids`, high-stress roads included
   (`scripts/sql/connectivity/block_verts.sql:16`, used as a super-source in
   `scripts/sql/connectivity/reachable_roads_low_stress_calc.sql:28`). Only the
   links after that start are limited to `link_stress = 1` (line 26). A
   high-stress road the two blocks share is therefore reached at cost 0, so
   `low_stress_cost = 0` for the pair.
2. **Shared-road shortcut**: `source.road_ids && target.road_ids` marks the pair
   low stress with no stress check
   (`scripts/sql/connectivity/connected_census_blocks.sql:64`).
3. **Zero-cost rule**: `WHEN COALESCE(high_stress_cost, 0) = 0 THEN TRUE`
   (`connected_census_blocks.sql:69`) accepts any low-stress cost when the
   shortest route costs 0, which is the case for every pair that shares a road.
   The high-stress search starts at cost 0 from all roads too
   (`reachable_roads_high_stress_calc.sql:31`).

Earlier measurements (2026-10-08, code of that date, from
`results/connectivity-tuning/<city>/diagnostics.txt`, not committed). They will
be measured again on today's `main` before any comparison:

| City             | FIPS    | Low-stress pairs | Only from a shared road | Through a real low-stress route |
| ---------------- | ------- | ---------------: | ----------------------: | ------------------------------: |
| Earlysville, VA  | 5124272 |               17 |                      17 |                               0 |
| Royalton, KY     | 2192968 |              532 |                     528 |                               4 |
| Kent Narrows, MD | 2443725 |              119 |                     105 |                              14 |

Removing the shortcut (rule 2) alone changed no pair in these cities, because
rule 1 already gives those pairs a low-stress cost of 0.

**These October numbers are superseded as a baseline.** The October runs came
before #1242, so every untagged residential street got 30 mph (stress 3) instead
of the state or city default (for example 25 mph in Virginia). Earlysville's
13.4 residential miles were all "speed assumed, stress 3". Since then, #1163
(low-order segment stress), #1107 (bike infrastructure direction) and #1355
(protected infrastructure on motorways and trunks) have also changed stress.
Re-running only the connectivity step on the October dumps would measure the fix
on a stress network that no longer exists. The baseline is therefore a fresh
full run on today's `main` (decided with Grace on 2026-12-11). Some pairs that
October counted as "only from a shared road" may now have a real low-stress
route.

## 3. Candidates Considered

| Candidate                                                                                                              | Verdict                             | Why                                                                                                                             |
| ---------------------------------------------------------------------------------------------------------------------- | ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| A. Start low-stress routing only from low-stress roads; drop rules 2 and 3                                             | Tested on 4 small cities (§5.1–5.3) | Removes every free connection; small-town scores drop 14–52 points                                                              |
| A′. A, plus a block always counts as low-stress connected to itself                                                    | Kept, extended by D2 (§5.4)         | Same as A between blocks; keeps the people and destinations inside a block's own boundary                                       |
| B. A′, plus a road counts for a block's low-stress start only if at least half of it lies within 15 m                  | Tested (§5.6)                       | Drops the Gladtyle Lane case; drops some trail connections, to be checked on the map                                            |
| C. A′, plus a 10 m block–road band instead of 15 m                                                                     | Tested (§5.6)                       | Drops the Gladtyle Lane case with one parameter; also drops short paths in Odessa, to be checked on the map                     |
| D. A′, plus a road counts for a block's low-stress side if it enters the block or at least half of it lies within 15 m | Tested (§5.7)                       | Drops Gladtyle Lane, keeps the Kent Narrows trail                                                                               |
| D2. D's list for both searches                                                                                         | Chosen (§5.7)                       | Same as D, and shortest routes use the same roads, which fixes ratios against a 0 m shortest route; changes access denominators |
| D2b. D2, but a block connects to itself only if one of its own roads is low stress                                     | Rejected (§5.11)                    | Sends towns with no low-stress road to 0; whether a block has a low-stress road says nothing about trips inside it              |
| Drop the shared-road shortcut (rule 2) only                                                                            | Rejected                            | Measured 2026-10-08: changes no pair, because rule 1 already gives those pairs a cost of 0 (see §2)                             |

## 4. Evaluation Method

All results are real runs, made on 2026-12-11 on commit `f147fa0` (`main`, bna
3.3.0), PostgreSQL 18.1 with PostGIS 3.6.1 and pgRouting 4.0.0 (the project's
Docker Compose database), on macOS.

1. **Fresh full run per city on `main`**, each in its own database on the same
   server (`earlysville`, `kent_narrows`, `royalton`, `odessa`). Grace ran them
   outside the sandbox, which blocks Docker and the Census hosts:

   ```bash
   psql "$DATABASE_URL" -c "CREATE DATABASE <db>;"
   DATABASE_URL=<server>/<db> uv run bna configure docker
   DATABASE_URL=<server>/<db> uv run bna run 'united states' <city> <region> <fips>
   ```

   Its export (`results/united states/<region>/<city>/26.12/`) is the baseline.

2. **Main vs. candidate on the same database.** A scratch script (not committed)
   copies `packages/lib/src/bna/lib/scripts/sql/` twice and applies the
   candidate to one copy. It then calls `bna.lib.core.compute.connectivity()`
   with each copy in turn on the city's database, and saves
   `neighborhood_connected_census_blocks` and `neighborhood_overall_scores`
   after each call. Only the SQL differs between the two calls. Before each
   call, the script drops `neighborhood_census_blocks.reachable_blocks`:
   `census_blocks.sql:114` adds that column without dropping it first, so the
   connectivity step can't otherwise run twice on one database.

3. **Harness check.** In all four cities, the re-run with `main`'s SQL
   reproduces the full run's export exactly: 0 of 25 / 159 / 1,186 / 558 pairs
   and 0 scores differ.

4. **Pair classification.** A road is _low stress_ when `ft_seg_stress = 1` or
   `tf_seg_stress = 1`, the same test the candidate uses for its starting roads.
   For each pair, the script records whether the two blocks share any road
   (`road_ids && road_ids`) and whether they share a low-stress road. It also
   records the low-stress and shortest costs under both versions of the SQL.

Candidate A, as a diff against `main`:

```diff
--- connectivity/block_verts.sql
     cb.geoid20,
-    v.vert_id
+    v.vert_id,
+    COALESCE(w.ft_seg_stress = 1 OR w.tf_seg_stress = 1, FALSE) AS low_stress

--- connectivity/reachable_roads_low_stress_calc.sql
-            WHERE  geoid20 = ''' || cb.geoid20 || '''',
+            WHERE  low_stress AND geoid20 = ''' || cb.geoid20 || '''',

--- connectivity/connected_census_blocks.sql ("set low_stress": the whole WHERE)
-WHERE EXISTS (... source.road_ids && target.road_ids)
-OR (low_stress_cost IS NOT NULL AND CASE
-        WHEN COALESCE(high_stress_cost, 0) = 0 THEN TRUE
-        ELSE low_stress_cost::FLOAT / high_stress_cost <= 1.25 END);
+WHERE
+    low_stress_cost IS NOT NULL
+    AND low_stress_cost::FLOAT <= 1.25 * high_stress_cost;
```

The high-stress search is unchanged and still starts from all roads, so the
shortest route stays the reference for the detour ratio. When two blocks share a
high-stress road, the shortest route costs 0. The 1.25 ratio then requires a
low-stress cost of 0 too, which only a shared low-stress road gives.

## 5. Findings

### 5.1 Candidate A removes every free connection

| City (FIPS)                | Pairs | Low stress, `main` | …of which free¹ | Low stress, A | …through a shared low-stress road | …through a route |
| -------------------------- | ----: | -----------------: | --------------: | ------------: | --------------------------------: | ---------------: |
| Earlysville, VA (5124272)  |    25 |                 17 |               2 |            15 |                                15 |                0 |
| Kent Narrows, MD (2443725) |   159 |                119 |              63 |            56 |                                42 |               14 |
| Royalton, KY (2192968)     | 1,186 |                532 |             480 |            47 |                                43 |                4 |
| Odessa, FL (1251100)       |   558 |                224 |             174 |            50 |                                50 |                0 |

¹ Free: low stress in `main` with a low-stress cost of 0, although the two
blocks share no low-stress road.

- Under A, **no pair is low stress at a cost of 0 unless the two blocks share a
  low-stress road** (0 such pairs in every city), and **no pair becomes low
  stress**. Success bar 1 is met.
- Every pair that A drops was free, except 5 in Royalton (§5.3).
- Some dropped pairs do have a real low-stress route, but it is more than 25%
  longer than the shortest route: 36 pairs in Kent Narrows, 10 in Royalton and 2
  in Odessa. That is the detour rule of #1350, not this issue.
- Some blocks inside the boundary have no low-stress road at all: 0 of 5 in
  Earlysville, 3 of 13 in Kent Narrows, 72 of 92 in Royalton and 30 of 44 in
  Odessa. Under A these blocks reach nothing at low stress, not even themselves
  (§5.4).
- The connectivity step took the same time with both versions (1.5–5.5 s per
  city).

### 5.2 Scores drop sharply in all four cities, Odessa included

| City         | Overall, `main` | Overall, A | People      | Retail      | Recreation  |
| ------------ | --------------: | ---------: | ----------- | ----------- | ----------- |
| Earlysville  |           95.63 |      81.13 | 97.3 → 92.5 | 96.1 → 75.7 | 93.5 → 75.2 |
| Kent Narrows |           97.42 |      78.76 | 98.3 → 91.6 | 97.8 → 68.1 | 96.2 → 76.6 |
| Royalton     |           66.03 |      14.46 | 77.8 → 19.4 | 29.4 → 0.5  | 62.9 → 9.5  |
| Odessa       |           69.39 |      21.94 | 69.4 → 19.5 | 72.2 → 30.4 | 75.4 → 21.3 |

The total low- and high-stress mileage doesn't change, because candidate A only
changes connectivity.

**Odessa is not a control.** It was chosen as one because about 7% of its
mileage is low stress. But none of its 224 low-stress pairs came from a
low-stress route: all of them came from shared roads, and for 174 of them the
shared road was high stress. In the ft direction, only 2.9 of 49.4 miles are low
stress. Its 69.39 came almost entirely from free connections, so it belongs with
the small towns. Success bar 2 needs a city with a real low-stress network,
which makes Bend, OR (not run yet) the only control.

### 5.3 Five Royalton pairs share a low-stress road that lies outside the boundary

Five Royalton pairs share a low-stress road and still lose low stress under A.
The shared roads (`road_id` 196 and 638) are paths that don't intersect the city
boundary. `block_verts.sql` has always left such roads out of the starting set
(`WHERE EXISTS … ST_Intersects(b.geom, w.geom)`). On `main`, these pairs
connected through another shared road inside the boundary, a high-stress one.
This follows the existing boundary rule; it isn't a defect in A.

### 5.4 Candidate A′: keeping blocks connected to themselves

The access scripts count a destination at low stress only through a `low_stress`
pair, and that includes a block's pair with itself (for example
`access_retail.sql:20-22`). Under A, a block with no low-stress road loses even
its own pair, so the people and destinations inside its own boundary stop
counting at low stress. A′ adds `source_blockid20 = target_blockid20 OR (…)` to
the `connected_census_blocks.sql` condition above.

| City         | Self-pairs low stress, `main` |  …A | Overall, A | Overall, A′ |
| ------------ | ----------------------------: | --: | ---------: | ----------: |
| Earlysville  |                             5 |   5 |      81.13 |       81.13 |
| Kent Narrows |                            13 |  10 |      78.76 |       78.90 |
| Royalton     |                            92 |  19 |      14.46 |       25.16 |
| Odessa       |                            44 |  14 |      21.94 |       30.22 |

**Decision (Grace, 2026-12-11): a block is always connected to itself.** People
can reach the destinations in their own block without riding on a high-stress
road. A′ is therefore the candidate carried forward, and Bend is tested with it.

### 5.5 Earlysville has only 5 census blocks

Earlysville's 3.07 square miles hold only 5 census blocks (1,153 people), which
together cover exactly the boundary: the data is clipped to the city line, so no
outside block is included. Its 25 pairs are 5 × 5, self-pairs included. The
largest block covers 1.53 square miles and holds 287 of the city's roads, and it
shares a low-stress road with each of the other four blocks. With so few pairs,
2 pairs moving is enough to change the score by 14.5 points, so Earlysville
shows the mechanism but says little about the size of the effect.

Under A, two blocks that share a low-stress road are still connected at cost 0,
however far apart the people in them live. In a block this large, that shared
road can be more than a kilometer from most of the block. Candidate A doesn't
address that (§7).

### 5.6 A fourth free connection: roads borrowed from across a high-stress road

**Reframe (2026-12-11).** Grace noticed that Earlysville's northern block
(…1012) stays connected to the central block (…1010) under A′. The two blocks
meet along Advance Mills Road (tertiary, stress 3). The only low-stress road
they share is Gladtyle Lane (OSM way 19779581), a 112 m residential street that
lies entirely inside the central block and starts at Advance Mills Road.

A road belongs to a block when the whole road segment lies within 15 m of the
block, or when **more than 30 m** of it does (`census_blocks.sql:142-157`,
`BlockRoad` in `core/compute.py:228-234`). Gladtyle Lane leaves Advance Mills
Road at a shallow angle, so 31 m of it lies within 15 m of the northern block.
It therefore counts as a road of both blocks, and A′ connects them at cost 0,
although reaching it from the northern block means riding on or crossing Advance
Mills Road. Rules 1–3 don't cause this; the block–road assignment does. Grace
asked to test a rule in this spike rather than leave it to a separate issue.

The 15 m band exists because mapped streets and the Census outlines rarely match
exactly. In Odessa, the midpoint of a block's road lies within 1.6 m of the
outline for half of the roads, 3.7 m for 75%, 7.4 m for 90% and 10.2 m for 95%
(roads within 15 m only). Gladtyle Lane has 11 / 21 / 31 / 41 m within a 5 / 10
/ 15 / 20 m band of the northern block.

Two rules were tested on top of A′:

- **B, half the road:** a road counts for a block's low-stress start and target
  only if at least half of the road segment lies within the 15 m band. A new
  `road_ids_own` column is built next to `road_ids` in `census_blocks.sql`; the
  high-stress search keeps `road_ids`.
- **C, a 10 m band:** `BlockRoad.buffer` goes from 15 to 10 m, which keeps the
  30 m minimum and changes `road_ids` for both searches. It is one parameter
  change.

| City         | A′ overall | B overall | B pairs lost | C overall | C pairs lost / gained |
| ------------ | ---------: | --------: | -----------: | --------: | --------------------: |
| Earlysville  |      81.13 |     70.32 |            2 |     70.32 |                 2 / 0 |
| Kent Narrows |      78.90 |     63.32 |           12 |     78.50 |                10 / 2 |
| Royalton     |      25.16 |     25.01 |            8 |     25.25 |                 5 / 0 |
| Odessa       |      30.22 |     30.22 |            0 |     24.44 |                18 / 0 |

Both drop the Gladtyle Lane pair. Neither gives a pair a low-stress connection
it lacked under A′ through the low-stress search. C's 2 gains in Kent Narrows
come from the high-stress search, whose shortest route changes with the band.
The pairs dropped elsewhere, and the shared low-stress road that connected them
under A′:

| City         | Dropped by | Shared low-stress road under A′                |
| ------------ | ---------- | ---------------------------------------------- |
| Kent Narrows | B and C    | Cross Island Trail, 299 m (way 1190803353)     |
| Kent Narrows | B only     | Unnamed path, 196 m (way 1458192076)           |
| Kent Narrows | C only     | Cross Island Trail pieces, 13 m and 5 m        |
| Royalton     | B and C    | Salt Lick Branch Road, 195 m (way 109832292)   |
| Royalton     | B and C    | Dawkins Line Rail Trail, 762 m (way 977110487) |
| Odessa       | C only     | 8 pairs over unnamed paths of 9–17 m           |
| Odessa       | C only     | Suncoast Trail, 117 m and 658 m (way 44999307) |

A few dropped pairs in Royalton and Kent Narrows shared no low-stress road. They
lost a real route instead, because it started from a road the block no longer
counts as its own, and the longer route failed the 1.25 ratio. Whether each
dropped pair was a real connection still needs a map check (§7).

### 5.7 Candidates D and D2: roads that enter the block or run along its edge

Grace's map check (2026-12-11): the Cross Island Trail (way 1190803353) is an
important bike path that should connect blocks. Under B and C it stays a road of
blocks 1003 (280 m inside) and 1002 (0 m inside, 258 m of it within 15 m: it
runs about 7 m outside the edge). Both rules drop it for block 4046, which the
trail crosses for only 8 m. Block 4046 is a sliver about 10 m wide on average
(2,852 m², no residents), directly between blocks 4001 and 1002, so the trail
can only cross it in a few meters. The unnamed 196 m path (way 1458192076) runs
16–97 m inside each of four blocks, but B drops it for two of them because less
than half of it is near each one.

This separates the real cases from Gladtyle Lane, which lies **0 m inside** the
northern block and is only near its edge, from across Advance Mills Road.

- **D:** a road counts for a block's low-stress start and target if at least 1 m
  of it lies inside the block, **or** at least half of it lies within the 15 m
  band. It must also be in `road_ids`. The high-stress search keeps `road_ids`.
- **D2:** D's list, used for both the low-stress and the high-stress search.
  `road_ids` itself is unchanged, because `access_trails.sql` and
  `features/paths.sql` also use it.

| City         | A′ overall | D overall | D lost / gained | D2 overall | D2 lost / gained |
| ------------ | ---------: | --------: | --------------: | ---------: | ---------------: |
| Earlysville  |      81.13 |     70.32 |           2 / 0 |      70.32 |            2 / 0 |
| Kent Narrows |      78.90 |     78.90 |           0 / 0 |      79.24 |           0 / 17 |
| Royalton     |      25.16 |     25.01 |           4 / 0 |      25.03 |            4 / 0 |
| Odessa       |      30.22 |     30.22 |           0 / 0 |      32.28 |            0 / 0 |

- Both drop the Gladtyle Lane pair and keep every Kent Narrows trail connection.
- **Kent Narrows, D2's 17 gains**: each had a real low-stress route of 443–813
  m. Under A′ the shortest route was 0 m, because the two blocks shared a
  loosely assigned road, so the ratio failed. With one list, the shortest route
  is 443–662 m and the ratio passes. These are not free connections.
- **Odessa, D2**: no pair changes its low-stress status, but the shortest-route
  cost of 48 pairs changes, and 8 pairs enter or leave the set of reachable
  pairs. That changes the denominators of the access scores (+2.06 overall).
- **Royalton, D and D2**: 1025 ↔ 1026 share a high-stress edge road (shortest
  route 0 m), while the low-stress route along Salt Lick Branch Road (way
  109832292), which crosses from one block into the other, costs 368 m. Any
  route longer than 0 m fails the 1.25 ratio: that is the detour rule of #1350.
  In 2036 → 2022 and 1011 → 1007, the source block lost the starting road of its
  only low-stress route; the reverse direction still connects. These two cases
  are not checked on the map yet.

**How D2 moves the denominators (Odessa).** A pair is written to
`neighborhood_connected_census_blocks` only if the shortest-route or the
low-stress search reaches one of the target block's roads within the maximum
trip distance (2,680 m). Every access score divides the destinations in
low-stress pairs by the destinations in **all** pairs (for example
`retail_low_stress` / `retail_high_stress` in `access_retail.sql:10-36`). D2
gives the shortest-route search fewer starting and target roads, so its costs
can only stay the same or grow: in Odessa 40 pairs got longer, none shorter, and
12 of them had been 0 m. Eight pairs disappeared from the table altogether. All
of them sit around the State Road 54 interchange with the Suncoast Parkway,
where A′ counted one 113 m trunk segment of State Road 54 (`road_id` 371, OSM
way 1016457249) as a road of many of the blocks meeting at that corner. Under D2
those blocks share no road and have no route between them within 2,680 m, so
their destinations leave the denominators and Odessa's score rises by 2.06. None
of the 8 pairs was low stress, so no numerator changes.

Example, blocks 121010316051007 (608 people) and 121010316023002 (1,268 people),
23 m apart across State Road 54 (map:
<https://www.openstreetmap.org/#map=17/28.18947/-82.54395>). On `main` they are
low-stress connected both ways at cost 0. Under A′ they are not low stress, with
a 0 m shortest route. Under D2, 3002 → 1007 has a 142 m shortest route (not low
stress), and 1007 → 3002 has no route anywhere in the directed network
(`pgr_dijkstraCost` with no distance limit), although 1007 still reaches 390
roads and 18 blocks. The likely cause is the one-way trunk lanes and ramps
together with the data being clipped at the city boundary.

**Decision (Grace, 2026-12-11): D2.** The low-stress and the shortest-route
searches must treat a block's roads the same way.

### 5.8 Bend, OR (control): D2 lowers the score by less than 1 point

Bend (FIPS 4105800) has 1,725 blocks in the city, 532,492 pairs and a real
low-stress network (548.6 of 721.7 miles low stress in the ft direction). Grace
ran the full analysis on `main` (2026-12-11, export `26.12.6`). The harness
loaded that export into the comparison tables instead of re-running `main` (the
re-run reproduced the export exactly in all four small cities, §4), and checked
that it matches the database: 0 of 532,492 pairs differ. It then ran D2 once.
Its 8 routing chunks ran in parallel; on Kent Narrows, a parallel D2 run matched
the serial one exactly (159 of 159 pairs).

| Score         | `main` |    D2 | Change |
| ------------- | -----: | ----: | -----: |
| Overall       |  35.56 | 34.57 |  −0.99 |
| People        |  39.93 | 38.98 |  −0.95 |
| Opportunity   |  31.94 | 31.34 |  −0.60 |
| Core services |  26.43 | 25.53 |  −0.90 |
| Retail        |  45.81 | 43.95 |  −1.86 |
| Recreation    |  42.52 | 41.78 |  −0.74 |
| Transit       |   5.01 |  5.01 |   0.00 |

- Low-stress pairs: 105,116 → 103,768 (−1.3%): 1,459 lost, 115 gained. Of the
  lost pairs, 1,056 shared only high-stress roads (free connections), 51 shared
  a low-stress road that D2 no longer counts for one of the blocks, and 352
  shared no road. 434 of the lost pairs have a real low-stress route that is
  more than 25% longer than the shortest route (#1350).
- Under D2, 93,689 low-stress pairs connect through a route and 10,079 through a
  shared low-stress road. No pair is low stress at a cost of 0 without a shared
  low-stress road. Success bar 1 holds.
- Success bar 2 holds: the control changes by −0.99 points overall, against
  −18.18 to −41.00 in the four small cities (`main` → D2: Earlysville 95.63 →
  70.32, Kent Narrows 97.42 → 79.24, Royalton 66.03 → 25.03, Odessa 69.39 →
  32.28).
- **Run time**: D2's whole connectivity step took 265 s on Bend (routing 93 s,
  pair matching 100 s, network 27 s). The full run took 13.8 hours because the
  Mac slept from 17:28, three minutes into the compute step, until morning
  (`pmset -g log`: 57 sleeps, with only short maintenance wakes). The fix
  doesn't change the run time.

### 5.9 Small towns with almost no low-stress miles

Grace listed ten towns that score over 50 in the 2026 City Ratings with almost
no low-stress mileage: Bolton, VT; Glendale, CO; Luke, MD; Trail, MN; Navajo,
NM; Lakeside, TX; Combine, TX; DeCordova, TX; Lowry Crossing, TX; and Odessa, FL
(§5.2). The FIPS codes come from the "2026 US City Ratings" sheet. Grace ran
fresh full analyses on `main` (2026-12-14, export `26.12`), then the harness
re-ran `main` and D2 on each database (`PARALLEL=1`). `main` reproduced each
export exactly (0 pairs and 0 scores differ). Glendale's first run failed: the
sheet stores its FIPS as `830350`, without Colorado's leading zero, so the TIGER
download for state `83` returned 404. It was re-run with `0830350`.

| City               | Published 2026 | `main` |    D2 | Change | Low-stress pairs (of all) |
| ------------------ | -------------: | -----: | ----: | -----: | ------------------------- |
| Bolton, VT         |          97.58 |  97.58 | 68.46 | −29.12 | 7 → 3 (of 9)              |
| Glendale, CO       |          92.97 |  92.97 | 48.58 | −44.39 | 28 → 6 (of 36)            |
| Luke, MD           |          87.90 |  87.90 | 54.12 | −33.78 | 44 → 20 (of 64)           |
| Trail, MN          |          82.63 |  82.63 | 61.09 | −21.54 | 58 → 12 (of 144)          |
| Navajo, NM         |          69.24 |  66.87 | 13.88 | −52.99 | 64 → 14 (of 196)          |
| Lakeside, TX       |          67.93 |  66.00 | 17.20 | −48.80 | 278 → 45 (of 1,095)       |
| Combine, TX        |          65.30 |  65.48 | 23.89 | −41.59 | 224 → 49 (of 1,126)       |
| DeCordova, TX      |          64.64 |  64.64 | 15.93 | −48.71 | 220 → 38 (of 1,296)       |
| Lowry Crossing, TX |          62.81 |  57.80 | 22.29 | −35.51 | 109 → 25 (of 373)         |
| Odessa, FL (§5.7)  |          69.39 |  69.39 | 32.28 | −37.11 | 224 → 80 (of 558)         |

- Every lost pair shared only high-stress roads: none had a low-stress road in
  common, none lost a real route. D2 gains no pair anywhere.
- In Trail, Navajo, Lakeside, Combine, DeCordova and Lowry Crossing, almost
  every pair left under D2 is a block connected to itself (§5.4). For example,
  Lakeside keeps 45 low-stress pairs, all 45 of them self-pairs. These towns
  have 0 to 0.4 low-stress miles, and every block (or all but one) has no
  low-stress road to start from.
- The remaining scores (14 to 68) come almost entirely from those self-pairs.
  Bolton (3 blocks with 15, 4 and 4 people) and Trail (13 blocks; 40 people in 5
  of them) stay at 61 to 68 because, with so few blocks, a block reaching only
  itself still reaches a large share of the people near it. That is closer to
  the "large rural blocks" question (§7) than to a free connection.
- `main` differs from the published score in Navajo, Lakeside and Lowry Crossing
  (by 2 to 5 points), from OSM and code changes since April 2026.
- One block in Lakeside (484391142074001) and one in Combine (482570508023019)
  drop out of the pairs table under D2: each touches its only road through the
  15 m buffer, so D2 gives it no road at all. Both have 0 people, so the scores
  above don't change, but a block like this that holds a destination would lose
  it (§7).

### 5.10 Pittsburgh, PA (second control): D2 lowers the score by half a point

Pittsburgh (FIPS 4261000, published 2026 score 33.63) has 7,249 blocks with
pairs, 4,824,368 pairs and 2,035 low-stress against 633 high-stress miles. Grace
ran the full analysis on `main` (2026-12-14, export `26.12`, 3,949 s). As for
Bend, the harness saved the database's `main` tables as the baseline (they match
the export: 0 of 4,824,368 pairs and 0 scores differ), then ran D2 once with the
routing chunks in parallel.

| Score         | `main` |    D2 | Change |
| ------------- | -----: | ----: | -----: |
| Overall       |  35.05 | 34.53 |  −0.52 |
| People        |  32.57 | 32.17 |  −0.40 |
| Opportunity   |  31.59 | 31.26 |  −0.33 |
| Core services |  22.91 | 22.81 |  −0.10 |
| Retail        |  56.47 | 55.80 |  −0.67 |
| Recreation    |  37.15 | 36.79 |  −0.36 |
| Transit       |  24.76 | 24.01 |  −0.75 |

- Low-stress pairs: 791,889 → 774,897 (−2.1%): 15,554 lost, 1,780 gained. Of the
  lost pairs, 10,802 shared only high-stress roads (free connections), 554
  shared a low-stress road that D2 no longer counts for one of the blocks, and
  4,198 shared no road. 4,206 of the lost pairs have a real low-stress route
  that is more than 25% longer than the shortest route (#1350).
- Under D2, 728,742 low-stress pairs connect through a route and 46,155 through
  a shared low-stress road. No pair is low stress at a cost of 0 without a
  shared low-stress road. Both success bars hold.
- One sub-score rises: technical and vocational college access goes from 11.07
  to 12.06 (+0.99), probably because D2 also changes which blocks count in the
  denominator (§5.7).
- **Run time**: D2's connectivity step took 1,595 s (routing 859 s, pair
  matching 487 s, network 42 s). `main`'s connectivity step was not timed alone
  on Pittsburgh, so this spike doesn't compare the two run times there.

### 5.11 Candidate D2b: a block connects to itself only through a low-stress road

Grace confirmed on the map that every road in Lakeside, TX is high stress, so
its blocks really shouldn't connect to each other. This raised whether a block
should still connect to itself (§5.4). D2b is D2 without the self-pair rule: a
block reaches itself only if one of its own roads (D2's list) is low stress,
because only then does the low-stress search start from it. The harness ran D2b
(`sql-fixD2b`, one changed `WHERE` in `connected_census_blocks.sql`) on the same
databases; `main` again matched every export.

| City               | `main` |    D2 |   D2b |
| ------------------ | -----: | ----: | ----: |
| Earlysville, VA    |  95.63 | 70.32 | 70.32 |
| Kent Narrows, MD   |  97.42 | 79.24 | 79.10 |
| Royalton, KY       |  66.03 | 25.03 | 14.30 |
| Odessa, FL         |  69.39 | 32.28 | 24.01 |
| Bolton, VT         |  97.58 | 68.46 |  6.16 |
| Glendale, CO       |  92.97 | 48.58 |  3.35 |
| Luke, MD           |  87.90 | 54.12 | 36.17 |
| Trail, MN          |  82.63 | 61.09 |  0.00 |
| Navajo, NM         |  66.87 | 13.88 |  5.31 |
| Lakeside, TX       |  66.00 | 17.20 |  0.00 |
| Combine, TX        |  65.48 | 23.89 |  6.13 |
| DeCordova, TX      |  64.64 | 15.93 |  0.00 |
| Lowry Crossing, TX |  57.80 | 22.29 |  0.00 |
| Bend, OR           |  35.56 | 34.57 | 34.56 |
| Pittsburgh, PA     |  35.05 | 34.53 | 34.53 |

- Cities whose blocks have low-stress roads barely change (Earlysville, Kent
  Narrows, Bend, Pittsburgh: within 0.15 points of D2). Towns with no low-stress
  road go to 0; towns with one or two keep 3 to 6 points.
- Neither rule can see inside a block. A block's low-stress road may be far from
  its people and destinations, and people may live right next to a destination
  in a block with no low-stress road, so D2b's test doesn't make trips inside a
  block more accurate; it only changes which way the guess errs.

**Decision (Grace, 2026-12-14): keep D2.** A block always counts as connected to
itself, as the BNA has always done, so scores stay consistent with earlier
methodology on this point. Trips inside a block are out of scope (§7).

## 6. Conclusion & Recommendation

**Verdict: Go** (decided with Grace, 2026-12-14).

Build candidate D2:

1. A block connects to another block only through a real low-stress route: the
   low-stress search starts only from the block's low-stress roads, and the
   shared-road shortcut (rule 2) and the zero-cost rule (rule 3) go away.
2. A block always counts as low-stress connected to itself (§5.4, §5.11), as the
   BNA has always done.
3. A road counts for a block, in both the low- and high-stress searches, only if
   it enters the block (at least 1 m inside) or at least half of it lies within
   the 15 m buffer (§5.6, §5.7). This removes roads borrowed from across a
   high-stress road (Gladtyle Lane) and keeps trails along narrow blocks (Cross
   Island Trail).

Evidence:

- **Success bar 1 (no free connections) holds everywhere**: in all 15 cities, no
  pair is low stress at a cost of 0 without a shared low-stress road
  (§5.7–5.10).
- **Success bar 2 (the controls barely move) holds**: Bend 35.56 → 34.57 (−0.99,
  §5.8), Pittsburgh 35.05 → 34.53 (−0.52, §5.10).
- **Small towns with almost no low-stress roads drop by 18 to 53 points** (§5.7,
  §5.9). Almost all of their lost pairs shared only high-stress roads. This was
  expected and isn't part of the success bar.
- `main` reproduced every export exactly before each comparison (§4).

Rejected along the way: dropping the shortcut alone (changes nothing), A without
self-pairs, B, C and D (§5.6, §5.7), and D2b (§5.11).

## 7. Still Open

- **Trips inside a block and large rural blocks**: a block always reaches itself
  (§5.4, §5.11), and two blocks that share a low-stress road connect at cost 0
  however large they are (§5.5). The BNA can't see where people and destinations
  sit inside a block, so this inflation comes from block size, not from rules
  1–3. Grace decided not to open an issue for it: it is a known limit of the
  BNA, to be written up as a learning at the end of this spike.
- **Map check of D2's remaining losses**: Royalton 2036 → 2022 and 1011 → 1007
  lost the starting road of their only low-stress route (§5.7).
- **Detour rule (#1350)**: Royalton 1025 ↔ 1026 share a high-stress edge road (0
  m shortest route) and have a 368 m low-stress route, which no ratio can
  accept.
- **Blocks left with no road**: under D2, a block whose roads only reach it
  through the buffer has no road, so it has no pairs at all, not even with
  itself (§5.9). This happened only to blocks with 0 people in the cities
  tested. The spec should decide whether such a block keeps its self-pair or
  falls back to its buffer roads.
- **Low-stress roads outside the boundary**: blocks never start from them
  (§5.3). Candidate A makes this existing behavior visible but doesn't change
  it.

## 8. Remaining Work

In priority order, for the specification:

1. **Implement D2 in the SQL** (`census_blocks.sql`, `block_verts.sql`,
   `reachable_roads_low_stress_calc.sql`, `connected_census_blocks.sql`), as in
   `sql-fixD2` (§4, §5.7), with tests.
2. **Blocks left with no road** (§7): decide whether such a block keeps its
   self-pair or falls back to its buffer roads.
3. **Run time**: time `main` against D2 on a large city (for example with
   `bna-bench`); this spike measured only D2 on Pittsburgh (§5.10).
4. **Update expected results**: the end-to-end city fixtures and any test that
   checks scores.
5. **Methodology documentation and release notes**: explain the change and why
   small towns drop in the next City Ratings batch; add a CHANGELOG entry.
6. **Map checks** still open in §7 (Royalton 2036 → 2022 and 1011 → 1007).
