---
title:
  Route costs run from road midpoints, so each end of a trip is off by half a
  road piece
date: 2026-12-21
updated: 2026-12-23
category: logic-errors
status: active
tags: [routing, link-cost, detour, connectivity, road-length, rural]
modules:
  [
    packages/lib/src/bna/lib/scripts/sql/connectivity/build_network.sql,
    packages/lib/src/bna/lib/scripts/sql/connectivity/connected_census_blocks.sql,
    packages/lib/src/bna/lib/scripts/sql/connectivity/reachable_roads_low_stress_calc.sql,
    packages/lib/src/bna/lib/scripts/sql/connectivity/reachable_roads_high_stress_calc.sql,
  ]
spec: packages/lib/specs/0002-hybrid-detour
related: [packages/lib/specs/0002-hybrid-detour/spike.md]
superseded_by:
---

# Route costs run from road midpoints, off by half a piece at each end

## Context

This came up in the hybrid detour spike (issue #1350, spike 0002 §5.6 and §5.8).
Some pairs of blocks failed the low-stress detour rule even though the
low-stress route was the obvious, direct trip. Status: **known limit, not
fixed**. The team decided to keep it separate from #1350; issue #1419 tracks it,
calls for a spike, and may conclude that it isn't worth fixing.

## Symptom

In Royalton, KY, blocks 2023 ↔ 2025 and 2023 ↔ 2026 sit on the Dawkins Line Rail
Trail, which runs straight between them. Yet the low-stress route counts as 288
m longer than the shortest route:

| Search     | Route                                             | Cost |
| ---------- | ------------------------------------------------- | ---: |
| Shortest   | trail road 43 (762 m) → Pine Ridge road 59 (42 m) |  402 |
| Low stress | trail road 43 (762 m) → trail road 390 (618 m)    |  690 |

Both routes are the same trip. Roads 43, 59 and 390 meet at one junction.

## What Did Not Work

- **Blaming a car route**: the shortest-route search is not a car route. It uses
  every link, trails included: `reachable_roads_high_stress_calc.sql:25-29` has
  no stress filter. Only the low-stress search filters on `link_stress = 1`
  (`reachable_roads_low_stress_calc.sql:29`).
- **Comparing costs to the same target road** (the "same road" rule, spike
  §5.6): it fixes Royalton but disagrees with three of Grace's Sisters map-check
  verdicts. Blocks with many roads pass too easily.

## Root Cause

`build_network.sql` makes each road piece a vertex and each move between pieces
at an intersection a link. That way a link can carry the crossing's stress, the
turn angle and the one-way direction. A link costs half of each piece
(`build_network.sql:463-464`):

```sql
UPDATE received.neighborhood_ways_net_link
SET link_cost = round((source_road_length + target_road_length) / 2);
```

In the middle of a trip the halves add up to whole pieces, but each end of the
trip is off by half a piece. `connected_census_blocks.sql:28-40` then takes the
minimum cost over all of the target block's roads, separately for each search.
In Royalton, stepping onto the 42 m stub costs 21 m, but stepping onto the 618 m
trail piece costs 309 m, which makes the gap of 288 m.

The bias goes both ways. In Kent Narrows (1007 → 4001), the shortest route
arrives on a 914 m piece of highway that ends at the block's edge. There the
midpoint cost (662 m) is closer to the real distance (about 735 m) than the
junction cost (205 m).

## Solution

Nothing changed yet. Measured impact (spike §5.8, with the target end moved from
midpoint to junction, under the 1.25-or-250 m rule):

- **Cities**: about 1% of low-stress pairs flip (Sisters 1.0%, Bend 0.9%,
  Bellingham 0.9%, Pittsburgh 1.0%), close to balanced between gained and lost.
  So scores barely move.
- **Rural towns with long pieces**: more flip (Royalton 12.5%, Kent Narrows
  5.0%). Median piece is 221 m in Royalton against 11–34 m in the cities.

Possible fixes, simplest first:

1. Cut long pieces (for example to at most 100 m) in `build_network.sql`.
2. Measure trips to where a road enters the block.
3. Use intersections as the network's vertices, a redesign better suited to the
   5.0 Python migration.

## Prevention

- When a pair fails or passes unexpectedly, trace both routes with
  `pgr_dijkstra` on `neighborhood_ways_net_link` before blaming the detour rule.
  Check the length of the last piece of each route.
- Expect rural results to be noisier than city results with any distance-based
  rule.
- Revisit when the spike of #1419 concludes, or when the network is rebuilt for
  5.0.
