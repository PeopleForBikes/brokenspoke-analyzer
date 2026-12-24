# Findings: Hybrid detour rule for low-stress connections

Everything non-obvious learned while implementing this feature: behavior that
looks like a bug unless you know it is deliberate, traps in the libraries and
tools, and what worked. Each entry says what the rule is, how it was caught, and
what it cost.

Status: complete for tasks 1-5; tasks 6-7 (CHANGELOG, pull request) are still to
do.

## 1. Behavior that does not survive a naive implementation

### 1.1 The code branch starts from the spec branch, not from `main`

The spec first planned to start `issues/1350/hybrid-detour-code` from `main`.
But `tasks.md` and this file exist only on the spec branch until #1416 merges,
so the code branch could not tick its tasks or record findings. It starts from
`issues/1350/hybrid-detour` instead, as spec 0001's code did (#1396 on #1394).
`tasks.md` task 1 and 7 and the design's Integration section were updated.

**Caught by**: starting task 1.

**Cost**: none. `bna-bench` still compares against the merge base with `main`,
which holds #1396.

**Update (2026-12-23)**: #1416 was squash-merged before the code pull request
opened, so the two code commits were replayed onto `main`
(`git rebase --onto main <last spec commit> issues/1350/hybrid-detour-code`) and
the pull request targets `main`. The checks of §3.1 ran before the replay,
against 8e27a6e; `main` since gained only #1401 and #1414, which change the
CLI's terminal output, and #1416, which changes no code.

## 2. Library and tooling traps

### 2.1 Bind parameters are pasted into the SQL as text, comments included

`dbcore.execute_sql_file` doesn't bind values: it replaces every `:<name>` in
the file's text with the value's `str()`, longest name first
(`packages/lib/src/bna/lib/database/dbcore.py:41-46`). So:

- `detour_max_ratio = 1.25` lands as the literal `1.25` and
  `detour_max_extra_length = 250` as `250`; the comparison works on the numbers,
  not on typed parameters.
- A `:name` inside a SQL comment is replaced too. That is harmless, but it is
  why the comment above the "set low_stress" `UPDATE` names the settings without
  the colon.

**Caught by**: reading `execute_sql_file` before passing a float setting.

### 2.2 A corrupt cached OSM file fails `bna prepare`, not the comparison

San Juan, PR failed in the S run with `ValueError: invalid OSM region file`
(`packages/lib/src/bna/lib/core/datasource.py:465`): the cached
`puerto-rico-latest.osm.pbf` no longer matched its checksum. `bna-bench`
prepares the inputs once, with the baseline, so the city is reported as `FAILED`
before either analysis runs; it says nothing about the change.

**Caught by**: the S report (`bna prepare failed (exit code 1)`) and the city's
`prepare.log`.

**Cost**: one extra run. Deleting
`~/Library/Caches/brokenspoke-analyzer/osm/puerto-rico-latest.osm.pbf*` made
`bna prepare` download it again, and the city then passed.

## 3. Method — what actually worked

### 3.1 Checking the properties on the exports of both refs

A run of `bna-bench` leaves only the last ref's tables in the database, so the
five properties of the design were checked on the exported
`neighborhood_connected_census_blocks` and `neighborhood_ways` files of each
city's `baseline/` and `candidate/` folders, as in spec 0001 (its `findings.md`
§2.3). The script was first run on an old Bend run with the 1.25-only rule on
both sides: it reported the 5,121 pairs that pass the new rule without the
label, and nothing else, so it catches a missing label.

Results, baseline 8e27a6e against 5d8b5c1 (now 4e79cea and 356e1fa on `main`).
Every property count is 0 in every city, no score is lower, and each spike
city's gain matches spike §5.7 to the hundredth:

| City                 | Overall score |  Gain | Low-stress pairs  |
| -------------------- | ------------- | ----: | ----------------- |
| Ancienne-Lorette, QC | 27.58 → 29.32 | +1.74 | 44 → 47           |
| Crested Butte, CO    | 99.87 → 99.91 | +0.04 | 11,180 → 11,212   |
| Orange, Australia    | 29.51 → 30.14 | +0.63 | 371 → 379         |
| Provincetown, MA     | 65.01 → 70.14 | +5.13 | 5,256 → 5,940     |
| Rehoboth Beach, DE   | 58.67 → 61.88 | +3.21 | 5,795 → 6,172     |
| Santa Rosa, NM       | 5.58 → 5.58   |  0.00 | 176 → 182         |
| Alvarado, TX         | 12.23 → 12.23 |  0.00 | 306 → 306         |
| Cañon City, CO       | 4.88 → 4.90   | +0.02 | 966 → 982         |
| Jackson, WY          | 81.02 → 83.86 | +2.84 | 18,167 → 20,041   |
| San Juan, PR         | 40.90 → 41.60 | +0.70 | 355,015 → 366,656 |
| Ypsilanti, MI        | 27.31 → 28.82 | +1.51 | 5,854 → 6,348     |
| Sisters, OR          | 36.01 → 37.78 | +1.77 | 4,756 → 5,302     |
| Bend, OR             | 34.57 → 35.88 | +1.31 | 103,768 → 108,889 |
| Bellingham, WA       | 40.90 → 42.33 | +1.43 | 157,805 → 165,463 |
| Pittsburgh, PA       | 34.53 → 36.08 | +1.55 | 774,897 → 817,822 |

The small towns spread more widely (0 to +5.13) than the cities (+1.31 to
+1.77): in a town with few blocks, a few new pairs move the score further.

**Cost**: about 4.5 hours of runs, mostly Pittsburgh (63 minutes per ref).
