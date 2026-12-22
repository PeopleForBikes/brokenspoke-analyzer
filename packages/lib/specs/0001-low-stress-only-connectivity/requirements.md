# Requirements Document: Connect census blocks only through a low-stress route

## Introduction

Issue
[#1353](https://github.com/PeopleForBikes/brokenspoke-analyzer/issues/1353): two
census blocks that share a street count as connected by low stress, even when
that street is high stress. Small cities where every road is high stress can
then score in the 90s. The spike in this folder (`spike.md`, verdict **Go**,
2026-12-14) tested candidate D2 on 15 cities. D2 removes every one of these free
connections, and moves the two control cities (Bend, OR and Pittsburgh, PA) by
less than 1 point. This feature builds D2.

D2 changes three things. Two blocks connect at low stress only through a real
low-stress route, which starts from one of the source block's low-stress roads.
A block always counts as connected to itself, as the BNA has always done. And a
road counts as a block's road only if it enters the block or lies mostly along
it, which removes roads borrowed from across a high-stress road.

**In scope**:

- How the connectivity step assigns roads to blocks, starts the low-stress
  search, and decides whether a pair of blocks is low stress.
- Two new settings for the road rule.
- Checking the change with `bna-bench` on four cities, and measuring its run
  time.
- A CHANGELOG entry.

**Out of scope**:

- The 1.25 detour ratio itself (issue #1350, hybrid detour rule).
- Trips inside a block, and large rural blocks that connect at cost 0 through
  one shared low-stress road (spike §5.5, §7): a known limit of the BNA.
- Low-stress roads that lie outside the city boundary: blocks still never start
  from them (spike §5.3).
- Census block boundaries, the 15 m buffer and the 30 m minimum length.
- The stress of roads, and every other step of the analysis.
- Methodology documentation outside the CHANGELOG, and the City Ratings release
  notes.
- The map checks the spike left open (Royalton 2036 → 2022 and 1011 → 1007):
  done during discovery, D2 is right in both (`design.md`, "Royalton map
  checks").
- Moving any of this to Python: fixes stay in SQL until the 5.0 migration.

## Glossary

- **Block**: a census block in `neighborhood_census_blocks`, identified by
  `geoid20`.
- **Buffer band**: the block's outline buffered by `BlockRoad.buffer` (15 m):
  the block itself plus a 15 m band around it.
- **Block road**: a road listed in the block's `road_ids`. The list is used both
  to start a search from the block and to decide whether a search reached the
  block.
- **Low-stress road**: a road with `ft_seg_stress = 1` or `tf_seg_stress = 1`.
- **Low-stress search**: the per-block routing search over low-stress links only
  (`reachable_roads_low_stress_calc.sql`). Its cost to a target block is the
  pair's `low_stress_cost`.
- **Shortest-route search**: the per-block routing search over all links
  (`reachable_roads_high_stress_calc.sql`). Its cost to a target block is the
  pair's `high_stress_cost`.
- **Pair**: a row of `neighborhood_connected_census_blocks`: a source block and
  a target block, with `low_stress`, `low_stress_cost` and `high_stress_cost`.
- **Self-pair**: a pair whose source and target are the same block.
- **Free connection**: a pair marked `low_stress` with a `low_stress_cost` of 0
  although the two blocks share no low-stress road.
- **Detour ratio**: `low_stress_cost / high_stress_cost`; a pair passes when it
  is at most 1.25.
- **Control city**: a city with a real low-stress network, whose score should
  barely move: Bend, OR (FIPS 4105800) and Pittsburgh, PA (FIPS 4261000).

## Requirements

### Requirement 1: Assign to a block only the roads that belong to it

**User Story:** As a BNA analyst, I want a road to count for a block only if it
enters the block or runs along it, so that a block does not borrow a road that
lies across a high-stress road from it.

#### Acceptance Criteria

1. The system SHALL count a road as a block road only if it meets the existing
   rule (the whole road lies within the buffer band, or more than
   `BlockRoad.min_length` of it does) and at least one of these holds:
   - at least `BlockRoad.min_inside_length` (1 m) of the road lies inside the
     block;
   - at least `BlockRoad.min_band_share` (one half) of the road's length lies
     within the buffer band.
2. The system SHALL store the block roads in the existing `road_ids` column of
   `neighborhood_census_blocks`, with no new column, and export it as before.
3. The system SHALL use the same block roads to start both searches from a block
   and to match the target block's roads in both searches.
4. IF no road meets the rule of 1.1 for a block, THEN the system SHALL write no
   pair for that block, as source or as target, not even its self-pair.

### Requirement 2: Start the low-stress search only from low-stress roads

**User Story:** As a BNA analyst, I want a block's low-stress search to start
only from its low-stress roads, so that reaching a high-stress street next to
the block does not count as a low-stress trip.

#### Acceptance Criteria

1. WHEN the system runs the low-stress search for a block, it SHALL start the
   search only from the block roads that are low-stress roads.
2. IF a block has no low-stress block road, THEN its low-stress search SHALL
   reach no road.
3. WHEN the system runs the shortest-route search for a block, it SHALL start
   the search from all its block roads, as today.
4. The system SHALL keep leaving out of both searches' starting roads those that
   do not intersect the city boundary, as today.

### Requirement 3: Mark a pair low stress only through a low-stress route

**User Story:** As a BNA analyst, I want two different blocks to count as
low-stress connected only when a low-stress route joins them and passes the
detour ratio, so that sharing a street is not enough.

#### Acceptance Criteria

1. WHEN the source and the target of a pair are different blocks, the system
   SHALL mark the pair `low_stress` if and only if `low_stress_cost` is not null
   and `low_stress_cost` is at most 1.25 × `high_stress_cost`.
2. The system SHALL NOT mark a pair `low_stress` only because the two blocks
   share a road.
3. IF a pair's `high_stress_cost` is 0 and its `low_stress_cost` is null or
   greater than 0, THEN the system SHALL NOT mark it `low_stress`.
4. The system SHALL keep the detour limit at 1.25.

### Requirement 4: A block is always connected to itself

**User Story:** As a BNA analyst, I want a block to count as low-stress
connected to itself, so that the people and destinations inside a block still
count at low stress, as the BNA has always done.

#### Acceptance Criteria

1. WHEN a block's self-pair is written to
   `neighborhood_connected_census_blocks`, the system SHALL mark it
   `low_stress`, whatever the stress of the block's roads.
2. The system SHALL write a block's self-pair under the same conditions as
   today: the shortest-route search from the block reaches one of its own roads.

### Requirement 5: Settings for the road rule

**User Story:** As a BNA maintainer, I want the two thresholds of the road rule
to be named settings next to the existing ones, so that they are documented in
one place and can be tuned without editing SQL.

#### Acceptance Criteria

1. The system SHALL define `min_inside_length` (default 1, in meters) and
   `min_band_share` (default 0.5) as fields of `BlockRoad`, next to `buffer` and
   `min_length`.
2. WHEN the connectivity step runs `census_blocks.sql`, the system SHALL pass
   both settings to it as bind parameters.
3. The system SHALL define a lint placeholder for both settings, so that
   `just lint-sql` passes.

### Requirement 6: Check the change on real cities

**User Story:** As a BNA maintainer, I want the change compared against `main`
on the spike's key cities, so that the review rests on measured results rather
than on the spike's numbers alone.

#### Acceptance Criteria

1. WHEN `bna-bench run` compares the branch against `main` for Earlysville, VA;
   Kent Narrows, MD; Bend, OR; and Pittsburgh, PA, the branch's analysis SHALL
   finish without error in every city.
2. WHEN the branch's analysis of any of these cities has finished, no pair SHALL
   be `low_stress` with a `low_stress_cost` of 0 unless the source and the
   target are the same block or share a low-stress block road.
3. WHEN the branch's analysis of any of these cities has finished, every pair of
   two different blocks marked `low_stress` SHALL have a non-null
   `low_stress_cost` of at most 1.25 × `high_stress_cost`.
4. WHEN the branch's analysis of any of these cities has finished, every
   self-pair SHALL be `low_stress`.
5. WHEN the branch's analysis of a control city has finished, its overall score
   SHALL differ from `main`'s by at most 1.5 points.
6. IF a check of 6.2 to 6.5 fails, THEN the failing pairs or scores SHALL be
   recorded and explained before the change is proposed for review.

The spike's numbers (spike §5.7–5.10) are a reference, not an expected result:
`bna-bench` downloads fresh inputs, so the networks may differ from the spike's.

### Requirement 7: Measure the run time

**User Story:** As a BNA maintainer, I want to know whether the change makes the
analysis slower on a large city, so that the next City Ratings batch can be
planned.

#### Acceptance Criteria

1. The system SHALL be timed against `main` on Bend, OR with `bna-bench run`, on
   the same inputs.
2. WHEN the timing is done, its results SHALL be reported in the pull request
   description. No run-time limit applies.

### Requirement 8: Record the change

**User Story:** As a BNA user, I want the CHANGELOG to say that low-stress
connectivity changed, so that I know why small towns' scores drop.

#### Acceptance Criteria

1. The system SHALL add one short entry under `## [Unreleased]` in
   `CHANGELOG.md`, with the pull request number.
