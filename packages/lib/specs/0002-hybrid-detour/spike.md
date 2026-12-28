# Spike: Hybrid detour rule for low-stress connections

## Status

Concluded — Go: keep the 1.25 ratio and also accept a low-stress route at most
250 m longer than the shortest route, about one block over and back. See §6.

## 1. Intent

Issue #1350. Two census blocks connect at low stress only if the low-stress
route is at most 25% longer than the shortest route. On short trips, 25% is a
few dozen meters, so a short, real low-stress detour fails. The issue proposes a
hybrid rule: a pair passes when the low-stress route is within 25% **or** within
a fixed extra distance X of the shortest route.

**Question**: which X, if any, should the hybrid rule use? The candidates are X
= 100, 200, 400 and 800 m, with the 1.25 ratio kept.

**Reframed (2026-12-18, after the first map check, §5.5)**: Grace's intent is a
detour of **one block over**, that is, to the parallel street and back. X = 250
and 300 m were added to the candidates.

**Why now**: spike 0001 (#1353, pull request #1396) removed the free
connections, so a pair now connects at low stress only through a real low-stress
route. That made the detour rule the next thing that decides which pairs
connect, and it left cases that no ratio can accept (spike 0001 §7).

**Constraints that shaped scope**:

- The rule builds on #1396's SQL (blocks always connect to themselves; D2 road
  lists; no shared-road shortcut).
- It changes only the `low_stress` labelling of `connected_census_blocks.sql`;
  the routing searches stay as they are.
- Features and fixes stay in SQL until the Python migration (5.0).

**Success bar** (Grace, 2026-12-18), all three:

1. **One block over** (revised 2026-12-18, see below): the rule accepts a detour
   of about one block over and back in towns with a street grid (§5.5).
2. **No free connections**: no pair becomes low stress without a real low-stress
   route (property 1 of spec 0001 still holds).
3. **Map-checked pairs**: a sample of the newly connected pairs looks like a
   reasonable bike trip on the map.

The control cities' score change is reported but is not part of the bar.

**Bar 1 as first set (superseded)**: "short real low-stress detours that fail
25% today become connected, for example Royalton 1025 ↔ 1026 (368 m low-stress
route, 0 m shortest route)". After the map check and the block measurements
(§5.4, §5.5), Grace first reversed it ("nothing in Royalton connects"), then
withdrew that too, as the Royalton trail looked like a direct route (§5.6). The
trail's extra length turned out to come from the network's cost model, not from
a detour (§5.6). Bar 1 became "one block over".

## 2. Current Baseline

`packages/lib/src/bna/lib/scripts/sql/connectivity/connected_census_blocks.sql:57-64`
at `53c657e`:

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

`low_stress_cost` and `high_stress_cost` are route lengths in meters, from the
source block's roads to the nearest road of the target block, within the maximum
trip distance (`DEFAULT_MAX_TRIP_DISTANCE = 2680`,
`packages/lib/src/bna/lib/constant.py:25`). When two blocks share a road, the
shortest route is 0 m, so any low-stress route longer than 0 m fails the ratio.

Measured on the #1396 exports (§5.1), pairs of two different blocks:

| City         |     Pairs | Low stress today | Real low-stress route, fails 1.25 |
| ------------ | --------: | ---------------: | --------------------------------: |
| Earlysville  |        20 |                8 |                                 0 |
| Kent Narrows |       146 |               63 |                                27 |
| Bend         |   529,510 |          102,115 |                            40,582 |
| Pittsburgh   | 4,756,818 |          767,661 |                           286,951 |

## 3. Candidates Considered

| Candidate             | Verdict                 | Why                                                 |
| --------------------- | ----------------------- | --------------------------------------------------- |
| Ratio 1.25 (baseline) | Reference               | Current rule (#1396)                                |
| 1.25 OR X = 100 m     | Tested — see §5.1–5.3   | Below one block over in Sisters, Bend, Bellingham   |
| 1.25 OR X = 200 m     | Tested — see §5.1–5.5   | Suggested in the issue; about one block over        |
| 1.25 OR X = 250 m     | **Chosen** — see §6     | About one block over; matches every clear verdict   |
| 1.25 OR X = 300 m     | Rejected — see §5.6     | Accepts pair 11 ("not really"); above one block     |
| 1.25 OR X = 400 m     | Rejected — see §5.4     | Map check mixed                                     |
| Same road (§5.6)      | Rejected — see §5.6     | Disagrees with 3 verdicts; too easy for big blocks  |
| 1.25 OR X = 800 m     | Rejected — see §5.3–5.4 | Map check mostly "no"; Kent Narrows +16 from 1 pair |
| Other rule shapes     | Rejected before testing | Grace chose to pick X for the hybrid rule only      |

## 4. Evaluation Method

**Base**: branch `issues/1350/hybrid-detour`, created from `53c657e` (head of
pull request #1396). The hybrid rule changes only the labelling, so each X is
evaluated on the pair costs the routing already produced.

**Step 1, exports only (no database)**: `bna-bench` kept the candidate exports
of the #1396 runs under
`~/Library/Caches/bna-bench/runs/<run>/<city>/candidate/`. A script
(`detour_from_exports.py`, in the agent's scratch directory) reads
`neighborhood_connected_census_blocks.csv`, checks that today's labels equal the
1.25 rule, and counts the pairs that each X adds: a pair of two different blocks
is added when it has a low-stress cost, fails 1.25, and
`low_stress_cost - high_stress_cost <= X`. Python 3.14.7, run with `python3 -I`.

| City         | Run folder                        | Branch commit |
| ------------ | --------------------------------- | ------------- |
| Earlysville  | `20261216-202220-f147fa0-7c271a5` | `7c271a5`     |
| Kent Narrows | `20261216-214907-f147fa0-7c271a5` | `7c271a5`     |
| Bend         | `20261217-225309-4ab9aa2-53c657e` | `53c657e`     |
| Pittsburgh   | `20261217-005943-f147fa0-7c271a5` | `7c271a5`     |

`7c271a5` differs from `53c657e` only by the `ST_MakeValid` /
`ST_CollectionExtract` repair of block polygons (review of #1396).

**Step 2, scores**: fresh full runs at `53c657e` (`bna run`, Docker Compose
PostGIS, cached inputs), one database `d1350_<city>` per city, on 2026-12-18.
Then a script (`rescore.py`, in the agent's scratch directory, run with
`uv run python`) re-labels the pairs of each database with each rule:

```sql
low_stress = source_blockid20 = target_blockid20
    OR COALESCE(low_stress_cost IS NOT NULL AND (
        low_stress_cost::FLOAT <= 1.25 * high_stress_cost
        OR low_stress_cost - high_stress_cost <= :x), FALSE)
```

and re-runs every step of `compute.connectivity()` after
`connected_census_blocks.sql` (destinations, accesses, scores) on the same
database. The routing searches are not re-run: they don't depend on the rule.
The base rule (1.25 only) runs first and last. In every city, the base
re-labelling equals the full run's labels (0 mismatches) and both base re-runs
reproduce the full run's scores exactly, so the database ends as the full run
left it. Each variant took 3–50 s per city, and about 7 min in Pittsburgh.
Cities: spike 0001's set (Earlysville, Kent Narrows, Royalton, Odessa, its nine
extra small towns, Bend, Pittsburgh), plus Bellingham, WA (5305280) as a
mid-size city and Sisters, OR (4167950, small, 2026 score 38), which Grace knows
well enough to judge the map checks. Bellingham's only bench run compared other
branches (#1344/#1373), so it needs a fresh run; its inputs are cached.

## 5. Findings

### 5.1 Pairs each X adds, from the #1396 exports

Command (from the scratch directory, `R=~/Library/Caches/bna-bench/runs`,
`F=neighborhood_connected_census_blocks.csv`):

```sh
python3 -I detour_from_exports.py \
  earlysville=$R/20261216-202220-f147fa0-7c271a5/earlysville-virginia-united-states/candidate/$F \
  kent_narrows=$R/20261216-214907-f147fa0-7c271a5/kent-narrows-maryland-united-states/candidate/$F \
  bend=$R/20261217-225309-4ab9aa2-53c657e/bend-oregon-united-states/candidate/$F \
  pittsburgh=$R/20261217-005943-f147fa0-7c271a5/pittsburgh-pennsylvania-united-states/candidate/$F
```

Today's labels equal the 1.25 rule in every city (0 mismatches), and every pair
with a low-stress cost also has a shortest-route cost.

Extra meters (`low_stress_cost - high_stress_cost`) of the pairs that have a
real low-stress route but fail 1.25:

| City         | Min |  Q1 | Median |  Q3 |   Max |
| ------------ | --: | --: | -----: | --: | ----: |
| Kent Narrows |  40 | 120 |    120 | 551 |   730 |
| Bend         |   6 | 397 |    593 | 834 | 2,487 |
| Pittsburgh   |   6 | 345 |    552 | 837 | 2,669 |

Pairs added to today's low-stress pairs (in brackets: added pairs whose shortest
route is 0 m, that is, blocks sharing a road):

| City         | X = 100 m          | X = 200 m           | X = 400 m              | X = 800 m               |
| ------------ | ------------------ | ------------------- | ---------------------- | ----------------------- |
| Earlysville  | 0                  | 0                   | 0                      | 0                       |
| Kent Narrows | +6, 9.5% (4)       | +16, 25.4% (6)      | +17, 27.0% (6)         | +27, 42.9% (16)         |
| Bend         | +1,072, 1.0% (114) | +3,566, 3.5% (167)  | +10,332, 10.1% (208)   | +29,290, 28.7% (264)    |
| Pittsburgh   | +6,634, 0.9% (558) | +28,881, 3.8% (938) | +89,846, 11.7% (1,438) | +208,142, 27.1% (1,813) |

Largest ratio `low_stress_cost / high_stress_cost` among the added pairs with a
shortest route above 0 m: Kent Narrows 1.58 at every X; Bend 3.45, 15.08, 18.11,
56.92; Pittsburgh 5.80, 12.82, 34.00, 66.00.

What it means:

- **No free connections (bar 2)**: by construction, every added pair has a real
  low-stress route; the rule only relaxes how long it may be.
- **Earlysville gains nothing**: none of its failing pairs has a low-stress
  route at all, so no detour rule can help it.
- **Growth is gradual up to 200 m and steep after**: in the two larger cities,
  200 m adds about 3.5–3.8% low-stress pairs, 400 m about 10–12% and 800 m about
  27–29%. The median failing pair is 550–600 m longer, so 800 m accepts most of
  them.
- **Very large ratios on short trips**: with 400 m, a 20 m shortest route can
  pass with a 420 m low-stress route (ratio 21). These are the cases the issue
  aims at, but the largest ones need the map check (bar 3).
- Pair counts are not scores: the score impact needs step 2.

### 5.2 Overall scores for each X

Overall score (`neighborhood_overall_scores`, `overall_score`) and low-stress
pairs of two different blocks, from `rescore.py`:

| City (FIPS)                  | 1.25 only | X = 100 | X = 200 | X = 400 | X = 800 | Low-stress pairs: 1.25 → 100 / 200 / 400 / 800  |
| ---------------------------- | --------: | ------: | ------: | ------: | ------: | ----------------------------------------------- |
| Earlysville, VA (5124272)    |     70.32 |   70.32 |   70.32 |   70.32 |   70.32 | 8 → 8 / 8 / 8 / 8                               |
| Kent Narrows, MD (2443725)   |     79.24 |   79.45 |   79.45 |   79.45 |   95.90 | 63 → 69 / 79 / 80 / 90                          |
| Royalton, KY (2192968)       |     25.03 |   25.03 |   25.03 |   25.04 |   25.04 | 24 → 24 / 24 / 30 / 38                          |
| Odessa, FL (1251100)         |     32.28 |   32.28 |   32.28 |   32.28 |   32.28 | 36 → 36 / 36 / 37 / 37                          |
| Bolton, VT (5006475)         |     68.46 |   68.46 |   68.46 |   68.46 |   68.46 | 0 → 0 / 0 / 0 / 0                               |
| Glendale, CO (0830350)       |     48.58 |   48.58 |   48.58 |   48.58 |   48.58 | 0 → 0 / 0 / 0 / 0                               |
| Luke, MD (2448775)           |     54.12 |   54.12 |   54.12 |   54.12 |   54.12 | 12 → 12 / 12 / 12 / 12                          |
| Trail, MN (2765344)          |     61.09 |   61.09 |   61.09 |   61.09 |   61.09 | 0 → 0 / 0 / 0 / 0                               |
| Navajo, NM (3551420)         |     13.88 |   13.88 |   13.88 |   13.88 |   13.88 | 0 → 0 / 0 / 0 / 0                               |
| Lakeside, TX (4840744)       |     17.20 |   17.20 |   17.20 |   17.20 |   17.20 | 0 → 0 / 0 / 0 / 0                               |
| DeCordova, TX (4819570)      |     15.93 |   15.93 |   15.93 |   15.93 |   15.93 | 0 → 0 / 0 / 0 / 0                               |
| Lowry Crossing, TX (4844308) |     22.29 |   22.29 |   22.29 |   22.29 |   22.29 | 0 → 0 / 0 / 0 / 0                               |
| Sisters, OR (4167950)        |     36.01 |   36.38 |   37.06 |   38.54 |   39.01 | 4,612 → 4,742 / 5,013 / 5,365 / 5,513           |
| Bellingham, WA (5305280)     |     40.90 |   41.35 |   41.93 |   43.38 |   46.57 | 156,513 → 158,022 / 161,695 / 173,502 / 197,382 |
| Bend, OR (4105800)           |     34.57 |   35.00 |   35.59 |   36.90 |   39.63 | 102,115 → 103,187 / 105,681 / 112,447 / 131,405 |
| Pittsburgh, PA (4261000)     |     34.53 |   34.84 |   35.61 |   37.48 |   40.56 | 767,661 → 774,295 / 796,542 / 857,507 / 975,803 |

Combine, TX (4816216) is missing: its full run failed twice while detecting the
LODES year (a network timeout), to be re-run.

The Kent Narrows, Bend and Pittsburgh pair counts equal the export counts of
§5.1, so the fresh runs agree with the #1396 bench runs.

What it means:

- **Most small towns don't move at any X.** Nine of the thirteen small towns
  (counting Sisters) gain no pair even at 800 m, and Odessa and Royalton gain a
  few pairs but under 0.02 points. In these towns the detour limit is not what
  keeps blocks apart: they have almost no low-stress routes between blocks at
  all (seven of them have none).
- **Towns and cities with a real network gain steadily**: Sisters +0.4 / +1.1 /
  +2.5 / +3.0 points, Bend +0.4 / +1.0 / +2.3 / +5.1, Bellingham +0.5 / +1.0 /
  +2.5 / +5.7, Pittsburgh +0.3 / +1.1 / +3.0 / +6.0. Gains roughly double from
  200 to 400 m, and again from 400 to 800 m in the three larger cities.
- **One pair can swing a small town**: Kent Narrows gains 16.7 points from 400
  to 800 m, almost all from one pair (§5.3).

### 5.3 Known cases (bar 1)

**Royalton: the largest X that connects nothing is 287 m.** The pairs that have
a low-stress route but fail 1.25, by extra meters (`spike.run_pairs` in
`d1350_royalton`): 2023 ↔ 2025 and 2023 ↔ 2026 at 288 m (690 m low-stress route,
402 m shortest route), then 1025 ↔ 1026 at 368 m, then pairs at 690 m. So X =
100, 200 and 250 m connect nothing in Royalton, and 300 m connects the 2023
pairs.

**Royalton 1025 ↔ 1026** (`211539704001025`, `211539704001026`): low-stress
route 368 m, shortest route 0 m (the blocks share a high-stress road). Not low
stress under 1.25, 100 m or 200 m; **low stress from X = 400 m**, in both
directions. The Royalton score barely moves (25.03 → 25.04): the pair adds
little population or destinations.

**Kent Narrows at 800 m**: the ten pairs added between 400 and 800 m all share a
road (shortest route 0 m) and have low-stress routes of 551–730 m. One of them
drives the score: block `240358107002022` (281 people, the town's largest) ↔
`240358108004001` (45 people), with a 730 m low-stress route. The others link
blocks with no people. Whether this route is a reasonable bike trip is part of
the map check (§5.4).

### 5.4 Map check (bar 3) — in progress

Nineteen pairs that the hybrid rule adds in Sisters, picked from
`spike.added_x800` (one direction per pair) by the smallest X that connects
them: for each band, the two largest ratios, one pair that shares a road
(shortest route 0 m) and two pairs at random (`md5` order). Grace checks each
one on the BNA website. Query: `mapcheck_sample.sql` in the agent's scratch
directory.

| #   | First X | Picked because | Blocks (`41017000502` + …) | Shortest m | Low-stress m | Ratio | Road both blocks share  | Reasonable?  |
| --- | ------: | -------------- | -------------------------- | ---------: | -----------: | ----: | ----------------------- | ------------ |
| 1   |     100 | largest ratio  | 3043 → 3045                |         79 |          169 |   2.1 | —                       | Yes          |
| 2   |     100 | largest ratio  | 2005 → 2020                |         83 |          174 |   2.1 | —                       | Yes          |
| 3   |     100 | random         | 2002 → 2022                |          0 |           48 |     — | East Hood Ave           | Yes          |
| 4   |     100 | random         | 3025 → 3057                |        174 |          232 |   1.3 | —                       | Yes          |
| 5   |     100 | shares a road  | 2001 → 2023                |          0 |           48 |     — | East Hood Ave           | Yes          |
| 6   |     200 | largest ratio  | 2024 → 3041                |         47 |          185 |   3.9 | —                       | Yes          |
| 7   |     200 | largest ratio  | 3044 → 3056                |         78 |          246 |   3.2 | —                       | Yes          |
| 8   |     200 | random         | 2005 → 2007                |        299 |          489 |   1.6 | —                       | Iffy         |
| 9   |     200 | shares a road  | 3006 → 3052                |          0 |          129 |     — | N Pine St, W Barclay Dr | Yes          |
| 10  |     400 | largest ratio  | 2001 → 3041                |         30 |          373 |  12.4 | —                       | Maybe        |
| 11  |     400 | largest ratio  | 1006 → 2047                |         37 |          318 |   8.6 | —                       | Not really   |
| 12  |     400 | random         | 2007 → 3061                |        208 |          601 |   2.9 | —                       | Not really   |
| 13  |     400 | random         | 2001 → 2003                |        139 |          340 |   2.4 | —                       | Yes          |
| 14  |     400 | shares a road  | 1005 → 3036                |          0 |          230 |     — | unnamed trunk road      | Kind of      |
| 15  |     800 | largest ratio  | 3041 → 3058                |         30 |          462 |  15.4 | —                       | Probably not |
| 16  |     800 | largest ratio  | 3030 → 3035                |        104 |          771 |   7.4 | —                       | No           |
| 17  |     800 | random         | 3030 → 3039                |        216 |          839 |   3.9 | —                       | No           |
| 18  |     800 | random         | 1009 → 2000                |        950 |        1,416 |   1.5 | —                       | Not found    |
| 19  |     800 | shares a road  | 2010 → 2047                |          0 |          616 |     — | S Elm St                | No           |

### 5.5 What "one block over" measures to

Grace's intent (2026-12-18): a short detour should be accepted when it goes one
block over, to the parallel street, and back. That detour adds about twice the
depth of one block, the short side of a street block.

**Road pieces don't measure blocks.** The median length of a `residential` piece
of `neighborhood_ways` inside the boundary is 38–63 m in the cities with a
street grid (Pittsburgh's first quartile is 8 m), because the network is cut at
every junction, paths and crossings included.

**Census blocks do, in towns with a street grid.** For each populated census
block whose `ST_PointOnSurface` lies inside the boundary, the short and long
sides of its `ST_OrientedEnvelope`:

| City         | Blocks | Short side Q1 | Short side median | Short side Q3 | Long side median | 2 × short side median |
| ------------ | -----: | ------------: | ----------------: | ------------: | ---------------: | --------------------: |
| Sisters      |    118 |            74 |                97 |           112 |              178 |                   194 |
| Bend         |  1,480 |            87 |               110 |           191 |              208 |                   220 |
| Bellingham   |  1,101 |            85 |               106 |           162 |              171 |                   212 |
| Pittsburgh   |  5,946 |            45 |                59 |            98 |              162 |                   118 |
| Odessa       |     43 |           112 |               202 |           445 |              347 |                   404 |
| Kent Narrows |      5 |           230 |               726 |           903 |            1,835 |                 1,452 |
| Royalton     |     67 |           275 |               548 |         1,428 |            1,714 |                 1,096 |
| Earlysville  |      4 |         1,010 |             1,374 |         1,768 |            2,181 |                 2,748 |

What it means:

- In the three towns and cities with a street grid that gain from the rule
  (Sisters, Bend, Bellingham), **one block over adds about 190–220 m**, and up
  to 380 m for Bend's deepest quarter of blocks. Pittsburgh's blocks are smaller
  (about 120 m).
- This agrees with the map check: every pair up to 200 m looked reasonable
  except one "iffy", and the pairs beyond 300 m mostly did not (§5.4).
- In the rural towns, census blocks are not street blocks (Royalton's median
  short side is 548 m), so "one block" does not translate into a distance there.
  Royalton 1025 ↔ 1026 (368 m) is shorter than one of its own blocks.

### 5.6 The Royalton trail pairs: the two searches end at different roads

Grace (2026-12-18): Royalton 2023 ↔ 2025 and 2023 ↔ 2026 should connect; the
Dawkins Line Rail Trail runs directly between them, it is not a winding detour.
This withdraws the "nothing in Royalton connects" bar of §1.

From `neighborhood_reachable_roads_{low,high}_stress` in `d1350_royalton`,
source block 2023:

| Target road                          | Low-stress cost | Shortest cost |
| ------------------------------------ | --------------: | ------------: |
| 390, the rail trail in 2025 and 2026 |             690 |           690 |
| 59, a 42 m piece of Pine Ridge       |     unreachable |           402 |

`connected_census_blocks.sql` takes each cost as the minimum over **all** the
target block's roads, separately. So the shortest route (402 m) ends at the Pine
Ridge piece, which only clips the edge of both blocks (18 m and 10 m inside),
while the low-stress route ends at the trail. **Measured to the same road, the
trail route is exactly as long as the shortest route** (690 m both). Royalton
1025 ↔ 1026 is the same case: to road 523, 368 m low stress and 337 m shortest
(ratio 1.09); the 0 m shortest route ends at the shared high-stress road 250.

**Candidate "same road"**: a pair also passes when, for some road of the target
block, the low-stress cost to that road is at most 1.25 × the shortest cost to
that same road (`same_road.sql`, `same_road_pairs.sql` in the agent's scratch
directory). Pairs it adds to today's rule, against X = 200 m:

| City         | Low stress today | Failing, with a low-stress route | Same road adds | …also added by 200 m | …not by 200 m | 200 m only |
| ------------ | ---------------: | -------------------------------: | -------------: | -------------------: | ------------: | ---------: |
| Royalton     |               24 |                               14 |              7 |                    0 |             7 |          0 |
| Sisters      |            4,612 |                              916 |            512 |                  293 |           219 |        108 |
| Kent Narrows |               63 |                               27 |             27 |                   16 |            11 |          0 |
| Odessa       |               36 |                                2 |              2 |                    0 |             2 |          0 |

Against Grace's verdicts on the Sisters sample (§5.4), with X = 200 and 250 m:

| Rule      | Agrees with every clear verdict? | Disagrees on                                                     |
| --------- | -------------------------------- | ---------------------------------------------------------------- |
| X = 200 m | No                               | 13 (yes, 201 m extra: rejected)                                  |
| X = 250 m | Yes                              | —                                                                |
| Same road | No                               | 7 (yes: rejected), 13 (yes: rejected), 11 (not really: accepted) |

Pair 11 (1006 → 2047) shows the weakness of "same road": the target block is 37
m away by road, but the low-stress route reaches only a far road of it (road
213, 318 m by both searches), and that passes. Blocks with many roads (block
3036 has about 100) pass easily.

**First resolution (superseded)**: the shortest route was taken to be a car's
route, which would reach blocks 2025 and 2026 by Pine Ridge, so the trail route
would be a real 288 m detour. Both premises were wrong, as the traced routes
show.

**Traced routes** (`pgr_dijkstra` on `neighborhood_ways_net_link`, from block
2023's roads, with the filter `link_stress = 1` for the low-stress route only):

| Search     | Route                                             | Cost |
| ---------- | ------------------------------------------------- | ---: |
| Shortest   | trail road 43 (762 m) → Pine Ridge road 59 (42 m) |  402 |
| Low stress | trail road 43 (762 m) → trail road 390 (618 m)    |  690 |

- **Both routes are the same trip.** Both start on trail road 43, which touches
  block 2023 for only 11 m, and take one step. Roads 43, 59 and 390 meet at the
  same junction (`ST_Distance` = 0).
- **The 288 m is the cost model, not a detour.** The network has one vertex per
  road, and a step costs `(source_road_length + target_road_length) / 2`
  (`build_network.sql:463-464`): from the middle of one road to the middle of
  the next. Stepping onto the 42 m stub adds 21 m; onto the 618 m trail piece,
  309 m. 309 − 21 = 288.
- **The shortest-route search is not a car route**: it uses every link, trails
  and paths included (`reachable_roads_high_stress_calc.sql` has no stress
  filter).

So the Royalton trail pairs fail because of the cost model: a target block
reached through a long road, often an unsplit trail, looks farther away than one
reached through a short stub at the same junction. This is independent of the
detour rule, and X = 250 m stands. "Same road" stays rejected (it disagrees with
three Sisters verdicts).

### 5.7 Scores at 250 and 300 m

Same method as §5.2 (`XS=250,300 rescore.py`), on the cities that gain at least
one pair between 200 and 400 m; the other nine towns gain nothing even at 800 m,
so they cannot change. Base and both base re-runs reproduce the full runs in
every city.

| City         | 1.25 only | X = 200 | X = 250 | X = 300 |
| ------------ | --------: | ------: | ------: | ------: |
| Sisters      |     36.01 |   37.06 |   37.78 |   38.12 |
| Kent Narrows |     79.24 |   79.45 |   79.45 |   79.45 |
| Royalton     |     25.03 |   25.03 |   25.03 |   25.03 |
| Odessa       |     32.28 |   32.28 |   32.28 |   32.28 |
| Bend         |     34.57 |   35.59 |   35.88 |   36.23 |
| Bellingham   |     40.90 |   41.93 |   42.33 |   42.61 |
| Pittsburgh   |     34.53 |   35.61 |   36.08 |   36.52 |

Royalton doesn't change at 300 m although it gains its two trail pairs: none of
the three blocks has residents (§5.6).

### 5.8 Road-midpoint costs: how often they decide a pair

**Why the network works this way.** `build_network.sql` makes each road piece a
vertex and each move from one piece to the next at an intersection a link, so
that a link can carry the crossing's stress, turn angle and one-way direction
(`int_crossing`, `int_stress`, `turn_angle` in `neighborhood_ways_net_link`). A
link costs half of each piece (`build_network.sql:463-464`): in the middle of a
trip the halves add up to whole pieces, but each end of a trip is off by half a
piece.

**Measure.** `midpoint.sql` (agent's scratch directory, read-only) recomputes
both costs of every pair of two different blocks as "arrive at the junction of
the target road": for each road of the target block, `total_cost` minus half the
road's length (floored at 0), minimum over the roads. It then applies the chosen
rule (1.25 or 250 m) to the stored and to the adjusted costs. Only the target
end is corrected; the start end has the same bias but the tables don't record
the starting road.

| City         | Low stress at 250 m | Gained |  Lost | Pairs that flip |
| ------------ | ------------------: | -----: | ----: | --------------: |
| Royalton     |                  24 |      3 |     0 |           12.5% |
| Kent Narrows |                  80 |      0 |     4 |            5.0% |
| Sisters      |               5,158 |     27 |    25 |            1.0% |
| Bend         |             107,236 |    460 |   487 |            0.9% |
| Bellingham   |             164,171 |    690 |   711 |            0.9% |
| Pittsburgh   |             810,586 |  3,129 | 4,785 |            1.0% |

**Neither measure is right on long pieces**, in opposite directions:

- **Royalton 2023 → 2025/2026** (§5.6): the long piece (trail 390, 618 m) lies
  inside the target block. The midpoint charges the low-stress route 309 m for
  riding into the block; the junction measure gives 381 m for both routes, and
  the pairs connect (so does 1025 → 1026, in one direction).
- **Kent Narrows 1007 → 4001** (and three more pairs with block 4001): the
  shortest route arrives on road 56, a 914 m one-way piece of Blue Star Memorial
  Highway that starts 529 m from block 4001 and ends at its edge. The midpoint
  gives 662 m (205 + 457), close to the real ≈ 735 m to the block edge, and the
  813 m trail route passes (1.23). The junction measure gives 205 m, counting
  the route as arrived 529 m from the block, and the pair fails.

**How long the pieces are** (`neighborhood_ways`, whole network):

| City         | Median piece | Pieces over 300 m | Length in pieces over 300 m |
| ------------ | -----------: | ----------------: | --------------------------: |
| Pittsburgh   |         11 m |              1.1% |                       13.5% |
| Bellingham   |         22 m |              1.7% |                       17.9% |
| Bend         |         28 m |              2.0% |                       17.5% |
| Sisters      |         34 m |              2.0% |                       18.6% |
| Kent Narrows |         71 m |             10.7% |                       46.7% |
| Royalton     |        221 m |             42.4% |                       84.5% |

What it means: in cities the effect flips about 1% of low-stress pairs, close to
balanced, so scores barely move. It matters in rural towns with long pieces,
which already suffer from very large census blocks. It does not change the
choice of X. Possible fixes, simplest first: cut long pieces (for example to at
most 100 m) when building the network; measure trips to where a road enters the
block; or rebuild the network with intersections as vertices, a redesign better
suited to the 5.0 Python migration.

## 6. Conclusion & Recommendation

**Go**, with X = 250 m (Grace, 2026-12-18): two blocks connect at low stress
when the low-stress route is at most 1.25 × the shortest route **or** at most
250 m longer than it.

```sql
low_stress = source_blockid20 = target_blockid20
    OR COALESCE(low_stress_cost IS NOT NULL AND (
        low_stress_cost::FLOAT <= 1.25 * high_stress_cost
        OR low_stress_cost - high_stress_cost <= 250), FALSE)
```

The evidence:

- **One block over (bar 1)**: going one block over and back adds about 190–220 m
  in Sisters, Bend and Bellingham (§5.5); 250 m covers it for an average block
  with some room.
- **No free connections (bar 2)**: every pair it adds has a real low-stress
  route (§5.1).
- **Map check (bar 3)**: in Sisters, X = 250 m agrees with every clear verdict
  of Grace's (§5.4, §5.6): it accepts the nine "yes" pairs (all with detours up
  to 250 m) and rejects the "not really" and "no" pairs, all above 280 m.
- **Score impact** (§5.2, §5.7): Sisters +1.8, Bend +1.3, Bellingham +1.4, Kent
  Narrows +0.2, Pittsburgh +1.6 points. Nine of the thirteen small towns don't
  move, nor do Royalton and Odessa.

It does not connect the Royalton trail pairs (2023 ↔ 2025/2026) or 1025 ↔ 1026.
The trail pairs' 288 m comes from the network's cost model, not from a detour
(§5.6); that is a separate problem (§7).

## 7. Still Open

- **Road-midpoint costs** (§5.6, §5.8): each end of a trip is off by half a road
  piece. It flips about 1% of low-stress pairs in cities, in both directions,
  and matters more in rural towns with long pieces. Not addressed here; a
  candidate for the 5.0 network design, or for cutting long pieces in
  `build_network.sql`.
- **Combine, TX** has no run on this base (LODES year detection timed out
  twice). It is not needed for the verdict: like the other rural towns it is
  unlikely to have pairs within 250 m.
- Sisters pairs 20–24 (250 m band) and Kent Narrows 2022 ↔ 4001 (800 m only)
  were not map-checked; pairs 13 and 14 already cover the 250 m band.
- Pair 8 (2005 → 2007, 190 m extra) was "iffy"; the reason was not recorded.

## 8. Remaining Work

In priority order, for the specification:

1. **Change the rule** in `connected_census_blocks.sql` (§6), with the 250 m as
   a named setting rather than a literal, like the `BlockRoad` settings, and its
   sqlfluff placeholder.
2. **Stack it on #1396**: the rule assumes #1396's road lists and the removal of
   the shared-road shortcut.
3. **Check the properties** of spec 0001 (no free connection, self-pairs, no
   road no pair) still hold, and replace the detour-ratio property with the
   hybrid one.
4. **Compare with `bna-bench`** against #1396 on at least Sisters, Bend and
   Pittsburgh; the scores should equal §5.2 and §5.7.
5. **Methodology documentation and release notes**: explain the rule and its
   score impact in the next City Ratings batch; add a CHANGELOG entry.
