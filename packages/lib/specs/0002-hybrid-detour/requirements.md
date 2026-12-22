# Requirements Document: Hybrid detour rule for low-stress connections

## Introduction

Issue
[#1350](https://github.com/PeopleForBikes/brokenspoke-analyzer/issues/1350): two
census blocks connect at low stress only if the low-stress route is at most 25%
longer than the shortest route. On short trips, 25% is a few dozen meters, so a
short, real low-stress detour fails. The spike in this folder (`spike.md`,
verdict **Go**, 2026-12-18) settled the fix: keep the 25% and also accept a
low-stress route at most 250 m longer than the shortest route. That is about one
block over to the parallel street and back in towns with a street grid (spike
§5.5). In Sisters, OR it agrees with every clear verdict of Grace's map check
(spike §5.4, §5.6), and it raises the cities' scores by about 1 to 2 points
(spike §5.7).

This feature builds on spec 0001
(`packages/lib/specs/0001-low-stress-only-connectivity/`, pull request #1396).
After 0001, a pair of two different blocks connects at low stress only through a
real low-stress route, and a block always connects to itself. This feature
changes only the detour test that a real low-stress route must pass.

**In scope**:

- The rule that marks a pair of two different blocks `low_stress` in the
  connectivity step.
- Two named settings for the rule's thresholds: the detour ratio (1.25) and the
  extra length (250 m).
- Checking the change with `bna-bench` on the four spike cities and on the
  cities of the repository's `bna-bench` acceptance check.
- A CHANGELOG entry.

**Out of scope**:

- The routing searches and the costs they produce. In particular, route costs
  run from road midpoints, so each end of a trip is off by half a road piece.
  This keeps the Royalton trail pairs (2023 ↔ 2025/2026) from connecting (spike
  §5.6, §5.8). It is a separate problem, recorded in the learning
  `packages/lib/specs/learnings/logic-errors/road-midpoint-costs-skew-block-routes.md`,
  with an issue to come.
- Any other rule shape, such as comparing costs to the same target road (spike
  §5.6, rejected).
- Self-pairs, the block roads and where the low-stress search starts: spec 0001,
  unchanged.
- A command-line option for the thresholds.
- Timing the analysis: the rule only relabels pairs already computed.
- Methodology documentation outside the CHANGELOG, and the City Ratings release
  notes. These go with the next ratings batch.
- Moving any of this to Python: fixes stay in SQL until the 5.0 migration.

## Glossary

- **Block**: a census block in `neighborhood_census_blocks`, identified by
  `geoid20`.
- **Pair**: a row of `neighborhood_connected_census_blocks`: a source block and
  a target block, with `low_stress`, `low_stress_cost` and `high_stress_cost`.
- **Self-pair**: a pair whose source and target are the same block.
- **Low-stress cost**: the pair's `low_stress_cost`, in meters: the cost of the
  low-stress route, or null when the low-stress search doesn't reach the target
  block.
- **Shortest cost**: the pair's `high_stress_cost`, in meters: the cost of the
  shortest route over all links.
- **Extra length**: low-stress cost minus shortest cost.
- **Detour ratio**: low-stress cost divided by shortest cost.
- **Hybrid detour rule**: a pair passes when its detour ratio is at most the
  maximum ratio **or** its extra length is at most the maximum extra length.
- **Spike city**: one of Sisters, OR (FIPS 4167950); Bend, OR (4105800);
  Bellingham, WA (5305280); Pittsburgh, PA (4261000).
- **Acceptance city**: a city of `integration/e2e-cities-XS.csv` or
  `integration/e2e-cities-S.csv`, the lists of the `bna-bench` acceptance check
  in `CLAUDE.md`.
- **Test city**: a spike city or an acceptance city.
- **Baseline**: the merge base of `main` and the code branch. It holds the code
  of spec 0001 (pull request #1396, merged on 2026-12-22).

## Requirements

### Requirement 1: Accept a short detour as well as a 25% one

**User Story:** As a BNA analyst, I want a low-stress route that is only a short
distance longer than the shortest route to count as low stress, so that going
one block over to a quiet street does not fail on a short trip.

#### Acceptance Criteria

1. WHEN the source and the target of a pair are different blocks, the system
   SHALL mark the pair `low_stress` if and only if its low-stress cost is not
   null and at least one of these holds:
   - the low-stress cost is at most the maximum ratio × the shortest cost;
   - the extra length is at most the maximum extra length.
2. IF a pair's low-stress cost is null, THEN the system SHALL NOT mark it
   `low_stress`, whatever its shortest cost.
3. The system SHALL include both limits: a pair whose detour ratio equals the
   maximum ratio, or whose extra length equals the maximum extra length, passes.
4. The system SHALL keep marking every self-pair `low_stress`, as spec 0001
   does.
5. The system SHALL leave every pair's low-stress cost and shortest cost
   unchanged, and write the same pairs as the baseline.

### Requirement 2: Settings for the detour rule

**User Story:** As a BNA maintainer, I want both thresholds of the detour rule
to be named settings next to the existing ones, so that they are documented in
one place and can be tuned without editing SQL.

#### Acceptance Criteria

1. The system SHALL define a settings group for the detour rule with two fields:
   the maximum ratio (default 1.25) and the maximum extra length (default 250,
   in meters).
2. WHEN the connectivity step runs the script that marks pairs `low_stress`, the
   system SHALL pass both settings to it as bind parameters.
3. The system SHALL define a lint placeholder for both settings, so that
   `just lint-sql` passes.
4. The system SHALL NOT add a command-line option for either setting.

### Requirement 3: Check the change on real cities

**User Story:** As a BNA maintainer, I want the change compared against the
baseline on the spike cities and on the acceptance cities, so that the review
rests on measured results rather than on the spike's numbers alone.

#### Acceptance Criteria

1. WHEN `bna-bench run` compares the branch against the baseline for each test
   city, the branch's analysis SHALL finish without error in every city.
2. WHEN the branch's analysis of a test city has finished, every pair of two
   different blocks marked `low_stress` SHALL have a non-null low-stress cost
   that passes the hybrid detour rule with the default settings.
3. WHEN the branch's analysis of a test city has finished, every pair of two
   different blocks with a non-null low-stress cost that passes the hybrid
   detour rule SHALL be marked `low_stress`.
4. WHEN the branch's analysis of a test city has finished, no pair SHALL be
   `low_stress` with a low-stress cost of 0 unless the source and the target are
   the same block or share a low-stress block road (spec 0001, property 1).
5. WHEN the branch's analysis of a test city has finished, every self-pair SHALL
   be `low_stress`.
6. WHEN the branch's analysis of a test city has finished, its overall score
   SHALL be at least the baseline's.
7. WHEN the branch's analysis of a spike city has finished, its gain over the
   baseline SHALL be within 1 point of the spike's gain for that city (spike
   §5.7: Sisters +1.77, Bend +1.31, Bellingham +1.43, Pittsburgh +1.55).
8. IF a check of 3.2 to 3.7 fails, THEN the failing pairs or scores SHALL be
   recorded and explained before the change is proposed for review.

The spike's numbers are a reference, not an exact expected result: `bna-bench`
downloads fresh inputs, so the networks may differ from the spike's.

The acceptance check of `CLAUDE.md` passes only when every file is `SAME`. This
feature changes `low_stress` labels and scores on purpose, so `DIFFERS` (exit
code 1) is the expected result in a city with a street grid, and `SAME` (exit
code 0) in a city where no pair changes. Criteria 3.1 to 3.6 replace its pass
rule for this feature.

### Requirement 4: Record the change

**User Story:** As a BNA user, I want the CHANGELOG to say that the detour rule
changed, so that I know why cities' scores rise.

#### Acceptance Criteria

1. The system SHALL add one short entry under `## [Unreleased]` in
   `CHANGELOG.md`, with the pull request number.
