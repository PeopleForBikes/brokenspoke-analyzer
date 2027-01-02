# Requirements Document: Footway crossings tagged only with `crossing=*`

## Introduction

Issue
[#1422](https://github.com/PeopleForBikes/brokenspoke-analyzer/issues/1422): a
road crossing mapped as a plain `highway=footway` with a `crossing=*` tag, but
without `footway=crossing`, is not recognised as a crossing. It falls through to
the ordinary footway rule, which keeps a footway only with `bicycle=designated`,
or with `bicycle=yes`/`permissive` and a width of at least 8 ft. Most of these
crossings have neither, so they are deleted from the network and leave a gap
where a path crosses a road. On the `bna-bench` extracts of 2026-12-17, clipped
to the city boundary, 118 such ways are dropped in Pittsburgh, PA and 1 in Bend,
OR.

The fix recognises these ways as crossings and treats them exactly like
`footway=crossing` ways today: they become paths marked as crossings, under the
same access condition, so they stay out of the bike-infrastructure and mileage
counts like other crossings.

**In scope**:

- Recognising a `highway=footway` way as a crossing from its `crossing` tag, for
  the values listed in the glossary.
- Checking the change with `bna-bench` on the cities of the repository's
  acceptance check, then on Bend, OR and Pittsburgh, PA.
- One CHANGELOG entry.

**Out of scope** (decided in the issue):

- Applying the value list to existing `footway=crossing` ways: a
  `footway=crossing` with `crossing=informal` keeps counting.
- `highway=footway` + `bicycle=yes` paths and sidewalks (#1351, closed: part of
  the unpaved paths work).
- Crossings on `highway=path` or `highway=cycleway`, which are already kept.
- Stress. Whether crossing the road is low stress is still decided at the
  intersection (road speed and lanes, signals, islands), not by the `crossing`
  value.
- Porting the rule to the Python pipeline (release 5.0): the fix stays in SQL.

## Glossary

- **Footway**: an OSM way tagged `highway=footway`.
- **Crossing footway**: a footway tagged `footway=crossing` or
  `footway=traffic_island`. These are recognised as crossings today.
- **Listed crossing value**: one of `marked`, `unmarked`, `uncontrolled`,
  `zebra`, `traffic_signals`, `pedestrian_signals`. Other values, such as
  `informal`, `no` or rare ones like `pavement`, are left out on purpose.
- **Tagged crossing**: a footway whose `crossing` tag is a listed crossing
  value, whatever its `footway` tag (another value, or none).
- **Access condition**: the condition every class rule of `functional_class.sql`
  applies today: no `access` tag, or `access=no` with `bicycle` set to `yes`,
  `permissive` or `designated`, or any `access` value other than `no` and
  `private`.
- **Crossing segment**: a row of `neighborhood_ways` with
  `functional_class = 'path'` and `xwalk = 1`. Crossing segments are left out of
  the path mileage and of the bike infrastructure.
- **Rescued way**: a way the baseline deletes as unconnected (it touches no
  other way at either end) and the candidate keeps because it now touches a
  tagged crossing.
- **Baseline / candidate**: the two refs `bna-bench` compares: the merge base of
  `main` and the branch, and the branch.

## Requirements

### Requirement 1: Recognise tagged crossings

**User Story:** As an analyst, I want a footway mapped with only a `crossing`
tag to count as a crossing, so that paths that cross a road there stay connected
in the network.

#### Acceptance Criteria

1. WHEN a tagged crossing meets the access condition, the system SHALL give each
   of its segments `functional_class = 'path'` and `xwalk = 1`.
2. WHEN a tagged crossing is also kept by the ordinary footway rule
   (`bicycle=designated`, or `bicycle=yes`/`permissive` and at least 8 ft wide),
   the system SHALL still set `xwalk = 1` on its segments, as it does today for
   a crossing footway kept by that rule.
3. IF a tagged crossing does not meet the access condition, THEN the system
   SHALL classify it as it does today.
4. IF a footway that is not a crossing footway has no `crossing` tag, or a
   `crossing` value that is not a listed crossing value, THEN the system SHALL
   classify it as it does today.

### Requirement 2: Leave everything else unchanged

**User Story:** As an analyst, I want only the tagged crossings to change, so
that the scores of other cities and ways do not move for unrelated reasons.

#### Acceptance Criteria

1. The system SHALL classify crossing footways as it does today, whatever their
   `crossing` tag.
2. The system SHALL classify ways whose `highway` is not `footway` as it does
   today.
3. The system SHALL compute stress, bike infrastructure and mileage with today's
   rules; tagged crossings SHALL be left out of the path mileage and of the bike
   infrastructure, like every other crossing segment.

### Requirement 3: Check on real cities

**User Story:** As a reviewer, I want the change compared with `main` on real
cities, so that I can see it adds the missing crossings and nothing else.

#### Acceptance Criteria

1. WHEN `bna-bench` compares the candidate with the baseline on
   `integration/e2e-cities-XS.csv`, `integration/e2e-cities-S.csv`, Bend, OR
   (4105800) and Pittsburgh, PA (4261000), the candidate analysis SHALL succeed
   in every city.
2. In every city, every row of `neighborhood_ways` that only the candidate has
   SHALL be either a segment of a tagged crossing that is a crossing segment, or
   a segment of a rescued way.
3. In every city, every row of `neighborhood_ways` whose values differ between
   the refs SHALL be a segment of a tagged crossing that the baseline kept as
   `functional_class = 'path'` with no `xwalk`, and its only difference SHALL be
   `xwalk = 1` in the candidate.
4. In every city, every row of `neighborhood_ways` that the baseline has SHALL
   also be in the candidate.
5. The number of distinct tagged crossing ways the candidate adds SHALL be at
   most 118 in Pittsburgh and at most 1 in Bend.
6. The pull request SHALL report, for each city, both refs' overall scores, the
   number of tagged crossing ways and rescued ways added, and the number of rows
   changed by criterion 3.

### Requirement 4: Changelog

**User Story:** As a user of the analyzer, I want the fix listed in the
changelog, so that I know why scores may move.

#### Acceptance Criteria

1. The system SHALL have one entry for this fix under `## [Unreleased]` /
   `### Fixed` in `CHANGELOG.md`, with the pull request number.
