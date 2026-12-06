# Spike: Reviving `bna-bench` — comparing a branch against a baseline

## Status

Concluded — Conditional Go (2026-12-05): a branch-versus-baseline tool is still
worth it, rebuilt around a results comparator that filters out run-to-run noise,
with hyperfine as the timer, as a new `bna-bench` workspace member that runs
inside the agent sandbox. See §6.

## 1. Intent

Is a dedicated tool that compares a branch of the analyzer against a baseline
(speed **and** results) still worth having now that coding agents such as Claude
Code usually establish a baseline before a large change? If it is, what shape
should it take? If it is not, the leftover `bna-bench` mentions should be
removed from the repository.

`bna-bench` was planned as a workspace member (`specs/0002-uv-workspace`
mentions it as "in progress on another branch") but no code for it exists on any
branch, local or remote. What the team actually did is what PR
[#1124](https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1124) shows:
hyperfine driving `git checkout <branch>; uv run bna run-with compose …` for
each city, one city at a time, then a person comparing scores by eye.

The spike informs three decisions:

1. Build a bench tool (Go / Conditional Go), or rely on agents and ad hoc
   commands (No-Go).
2. If built, what it measures and how it compares results.
3. Whether to delete the `bna-bench` leftovers (mentions in `specs/0002`, the
   empty `bna-bench` branch).

**Uses the tool must serve** (agreed 2026-12-05):

- **Performance**: wall-clock time of a branch against `main`, per city.
- **Same results**: prove that a refactor or performance PR leaves the results
  unchanged.
- **Intended differences**: v4 is mainly a methodology bugfix, so most PRs
  change scores on purpose. The tool must show what moved, where and by how
  much, so reviewers can judge it.
- **v4 → v5** (stretch): the tool was not designed for a comparison as large as
  v4 against the v5 Python rewrite, but nothing should prevent it.

**Constraints that shaped scope**:

- v4 ships mid-January 2027; v5 (end of summer 2027) removes Docker, PostGIS and
  the external tools. Any investment must pay off before v5 and, ideally, carry
  over to it.
- Agents get no Docker access (#1316): inside the nono sandbox the database is
  started by a person, and the agent drives `bna configure custom`, `bna run`
  and `bna configure reset` against `localhost:5432`.
- Results are exported as files (`results/<country>/<region>/<city>/<version>/`:
  GeoJSON, Shapefile, CSV), so a comparison must work from those exports.

**Success bar**: Go if, for a real PR, a bench run gives a reviewer something an
agent's ad hoc baseline does not reliably give: a timing with its noise, and a
results verdict (identical / which tables, columns and blocks changed) that is
free of false positives, from one command over a fixed corpus of cities. No-Go
if plain `hyperfine` plus `diff` (or an agent improvising the same) already does
that.

## 2. Current Baseline

- **No bench tool.** The closest is `bna-batch`
  (`packages/batch/src/bna/batch/main.py`), which runs `run_with.compose` for
  every city of a CSV file. It neither times the runs (a `--timed` flag exists
  only on the unmerged `timed-bna-batch` branch, commit `0100bc9`) nor compares
  results, and it needs Docker, so it does not work inside the agent sandbox.
- **City corpus**: `integration/e2e-cities.csv` (17 cities, split by size
  `XS`…`XXL` into `integration/e2e-cities-*.csv`).
- **How PRs were validated**: #1124 and #821 reported timings from hyperfine
  with `--runs 1` (no variance) and checked "identical scores" by hand. Open
  methodology PRs (#1318, #1163, #1107, #1051) carry no before/after evidence in
  their descriptions.
- **v5 plan**: the SQL-to-Python spec (`specs/0003-sql-to-python-migration`,
  only on `feature/nosql`) plans a `just validate-parity` harness that compares
  outputs with tolerances, modeled on `bikescore-bna`'s `parity.py`. This
  overlaps with the "results" half of a bench.

## 3. Candidates Considered

| Candidate                                                                                | Verdict                             | Why                                                                                                                                                                                                                                                                                          |
| ---------------------------------------------------------------------------------------- | ----------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. No tool: the agent (or person) improvises a baseline each time                        | Rejected — see §5.2, §5.3           | A naive comparison reports differences between two runs of the same code (4 to 5 files every time), and single timings hide ±4–8 % noise. Every session would have to rediscover the normalisation rules this spike found. Fixing #1328 removes the false positives but not the rest (§5.9). |
| B. Plain hyperfine + `diff -r` / checksums (the #1124 workflow, scripted)                | Rejected — see §5.2, §5.9           | Same false positives as A (fixing #1328 removes them, and B then answers "same or not" for refactors, but still cannot describe an intended change, §5.9); `git checkout` in the working tree also mixes both branches' data and results. hyperfine itself is kept as the timing engine.     |
| C. Revived `bna-bench`: hyperfine driving isolated trees + a semantic results comparator | Tested (prototype) — see §5.1–§5.10 | Separates real changes from noise (60/60 same-code pairs SAME; a real change localised to tables, columns and blocks), runs inside the agent sandbox, 2.4 s per city comparison.                                                                                                             |
| D. Python benchmark harnesses (asv, pytest-benchmark, CodSpeed)                          | Rejected before testing             | They time Python functions across commits. The unit here is a 15 s–1 h multi-process pipeline whose work happens in PostGIS, and none of them compares results.                                                                                                                              |
| E. Only build 0003's `validate-parity` for v5                                            | Folded into C                       | Same need (semantic comparison of exports); building the comparator now gives v4 PRs the benefit too, and v5 parity reuses it.                                                                                                                                                               |

## 4. Evaluation Method

- **Machine**: Apple M4 Pro, 14 cores, 48 GiB, macOS 27.2.1. Database:
  `just compose-up`
  (`ghcr.io/gui/pgrouting:18.1-trixie-postgis-3.6.1-pgrouting-4.0.0`: PostgreSQL
  18.1, PostGIS 3.6.1, pgRouting 4.0.0), started by a person outside the nono
  sandbox, `bna configure custom 4 4096 postgres`.
- **Tools**: hyperfine 2.0.0, uv 0.13.13, Python 3.15.2.
- **Trees under test**, each materialised outside the repository (agent scratch
  directory) with `git archive main | tar -x` and its own
  `uv sync --frozen --all-packages` (`git worktree` was tested afterwards,
  §5.10):
  - `main` at `c60acd2`;
  - `pr1318`: `main` + `gh pr diff 1318` (head `926a277`, "Consolidate lower
    order seg stress sql", a refactor). The `compute.py` hunk conflicts only
    with the later rename of `execute_sqlfile_with_substitutions` to
    `dbcore.execute_sql_file`, so the same parameter change was made by hand, as
    a merge would;
  - `pr1107`: `main` + `gh pr diff 1107` (head `76de80b`, contraflow and two-way
    bike lanes, a methodology fix), paths remapped from
    `brokenspoke_analyzer/scripts/sql/` to
    `packages/lib/src/bna/lib/scripts/sql/`.
- **Runner** (sandbox-compatible, no Docker): `run-tree.sh <tree> <args>` =
  `cd <tree> && .venv/bin/bna run --data-dir <shared-data-dir> <args>`. Every
  tree reads the **same** downloaded inputs; each exports to its own `results/`.
- **Timing, first round** (§5.3), after one manual run of `main` that downloaded
  the data, and **without `--warmup`**: that manual run only warmed `main`, an
  oversight a reviewer caught, corrected in the second round:

  ```bash
  hyperfine --runs 5 --prepare 'bna configure reset' \
    -L tree main,pr1318 --export-json santa-rosa.json \
    "./run-tree.sh {tree} 'united states' 'santa rosa' 'new mexico' 3570670"
  ```

- **Timing, second round** (§5.7, §5.8), after review: the same command with
  `--warmup 1`, then again with the order swapped (`-L tree pr1318,main`), and
  the compute stage timed on its own, prepare and import being done, untimed, in
  `--prepare` (the import code is identical in both trees, so `main`'s is used):

  ```bash
  D=data/santa-rosa-new-mexico-united-states
  hyperfine --warmup 1 --runs 5 \
    --prepare "bna configure reset && bna import all --data-dir $D \
      'united states' 'santa rosa' 'new mexico' 3570670" \
    -L tree main,pr1318 --export-json compute-only.json \
    "{tree}/.venv/bin/bna compute --data-dir $D \
      'united states' 'santa rosa' 'new mexico'"
  ```

- **Results comparison**: a stdlib-only prototype,
  `bench_compare.py <baseline-dir> <candidate-dir>`, kept in the scratch
  directory (not committed). It reads every CSV and GeoJSON export, matches rows
  by natural key (`road_id`, `geoid20`, `int_id`, `score_id`, `id`, block pairs,
  `feature_type`), ignores `tdg_id`, sorts array columns, compares numbers with
  a relative tolerance of 1e-9, skips Shapefiles (duplicates of the GeoJSON
  layers), and reports per file: SAME, or rows only on one side, changed cells
  per column with one example, and moved scores. Exit code 1 on any difference.
- **Cities**: Santa Rosa, NM (XS, 648 road segments, 142 census blocks) and
  Rehoboth Beach, DE (XS), from `integration/e2e-cities.csv`.
- All numbers below come from these runs; nothing is synthetic.

## 5. Findings

### 5.1 Exports are semantically deterministic, not byte-deterministic

Run: SHA-256 of each of the 32 exported files across the 12 Santa Rosa runs
already in the repository's `results/united states/new mexico/santa rosa/` (made
2026-12-01), then a per-column comparison.

| File                                                            | Distinct hashes in 12 runs | Cause                                                                                                                                                               |
| --------------------------------------------------------------- | -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `neighborhood_ways.geojson` / `.dbf`                            | 12                         | `tdg_id` is `uuid_generate_v4()` (`packages/lib/src/bna/lib/scripts/sql/prepare_tables.sql:9`); every other column and every geometry identical                     |
| `neighborhood_census_blocks.geojson` / `.dbf`                   | 12                         | `road_ids` built with `array((SELECT …))` and no `ORDER BY` (`connectivity/census_blocks.sql:144`): same sets, different order; row order also differs in 3/12 runs |
| `neighborhood_parks.geojson`, `neighborhood_retail.geojson`     | 2                          | `blockid20` arrays, same pattern (`connectivity/destinations/*.sql`)                                                                                                |
| `neighborhood_connected_census_blocks.csv`                      | 2                          | Row order only (identical once sorted, 14,547 rows)                                                                                                                 |
| the other 24 files, including `neighborhood_overall_scores.csv` | 1                          | —                                                                                                                                                                   |

A fourth source showed up on Rehoboth Beach (§5.4): `mileage.csv` totals differ
in the last digit (`0.12203984838758929` vs `0.1220398483875893`), because `SUM`
over floats (`features/calculate_mileage.sql:21`) does not add in a fixed order.

**Meaning**: any comparison of results has to normalise four things (a random
id, unordered arrays, row order, float rounding). None of them is visible from
the scores file alone.

### 5.2 A naive comparison cannot tell a refactor from noise

`diff -rq` between two `main` runs (same code, same inputs) reports 4 files
(`neighborhood_census_blocks.{dbf,geojson}`, `neighborhood_ways.{dbf,geojson}`).
`diff -rq` between `main` and `pr1318` reports the same 4 files. With the
comparator, all **60** pairs (6 `main` runs against each other and against 5
`pr1318` runs) are **SAME**.

**Meaning**: the default an agent or a person reaches for gives the same answer
whether the PR changed results or not. Either the reviewer is told "4 files
differ" for a pure refactor, or learns to ignore it and then misses a real
change. Candidate B is rejected on this alone.

### 5.3 Timing noise is 4–8 % on an XS city; single runs cannot see a 5 % change

| Tree     | Wall time, 5 runs (s)             | Mean ± σ       | CV    | Client CPU (mean) |
| -------- | --------------------------------- | -------------- | ----- | ----------------- |
| `main`   | 20.84, 20.46, 19.67, 21.45, 19.26 | 20.34 ± 0.88 s | 4.3 % | 10.53 s           |
| `pr1318` | 23.80, 22.02, 19.70, 19.47, 21.48 | 21.30 ± 1.78 s | 8.4 % | 10.71 s           |

hyperfine reports `pr1318` as "+4.7 %", well inside the noise. The `prepare`
stage alone is 1.80 ± 0.02 s (5 runs; 1.30 s with `--lodes-year 2024`, which
skips the LODES auto-detection request), so the noise comes from import and
compute in PostGIS, not from the network.

hyperfine's CPU and memory figures (1.4 GiB peak) cover only the `bna` client
process: the work done inside the PostgreSQL container is not counted, so only
wall time is meaningful for comparisons.

**Meaning**: the `--runs 1` practice of #1124 is enough for its 3–8× gains, but
not for the small effects most PRs have. That PR already showed it: the "16 %
slower" Crested Butte result turned out to be noise in a 5-run follow-up (1.04 ±
0.05). A bench must run several times and report σ.

_Partly superseded by §5.7 (2026-12-05, after review)_: most of this noise came
from the missing warm-up, not from PostGIS. The first `pr1318` run (23.80 s) was
its first run ever, compiling the tree's `.pyc` files.

### 5.4 #1318 changes no result; #1107 has nothing to change in XS cities

| City               | `pr1318` vs `main`                            | `pr1107` vs `main` | Wall time, 1 run (`main` / `pr1318` / `pr1107`) |
| ------------------ | --------------------------------------------- | ------------------ | ----------------------------------------------- |
| Santa Rosa, NM     | SAME (all 25 CSV/GeoJSON files, 60 run pairs) | SAME               | see §5.3                                        |
| Rehoboth Beach, DE | SAME                                          | SAME               | 16.4 / 15.2 / 15.8 s                            |

Rehoboth Beach first reported `mileage.csv` as different for both PRs; it was
the float noise of §5.1, fixed by keying the file on `feature_type` and using
the tolerance.

**Meaning**: #1318 now has before/after evidence its description lacked. #1107
shows that the default city corpus does not necessarily exercise the code a PR
changes (contraflow and two-way lanes, found by its author in Chicago and
Minneapolis). The bench must let the PR author choose cities, and say clearly
when a PR changed nothing on the corpus it ran on.

### 5.5 The comparator localises a real change

Run: `main` on Santa Rosa with `--city-speed-limit 25` against `main` with the
default (New Mexico's state default is 30 mph; a first try with 30 changed only
`residential_speed_limit.csv`, correctly).

```text
DIFFERS  neighborhood_ways.geojson: changed cells {'ft_seg_stress': 375, 'tf_seg_stress': 374}
         e.g. ft_seg_stress @ ('365',): 3 → 1
DIFFERS  neighborhood_connected_census_blocks.csv: changed cells {'low_stress': 2496, 'low_stress_cost': 2550}
DIFFERS  neighborhood_census_blocks.geojson: 96 blocks with a new overall_score
         e.g. overall_score @ ('350199616002064',): 17.64 → 62.93
SCORES   overall_score 18.51 → 36.81, total_miles_low_stress 9.8 → 48.0, …
```

It takes 2.4 s per city pair, stdlib only. Weakness: destination layers
(`neighborhood_parks.geojson`, …) have no key in the prototype, so it reports "8
rows only on each side" instead of the changed columns.

**Meaning**: this is the "intended differences" view a v4 methodology PR needs.
The chain from cause to effect is readable: 375 residential segments become low
stress → 2,496 block pairs become connected → the overall score doubles.

### 5.6 What the old workflow lacked, and what agents change

From #1124 and #821 and the open PRs:

- Branch switching happened in the working tree
  (`git checkout main; uv run bna …`): one branch at a time, and nothing
  guaranteed both read the same inputs. Isolated trees with a shared data
  directory (§4) fix both.
- `bna-batch` and `bna run-with compose` need Docker, so they cannot run in the
  agent sandbox. `bna run` against a database started by a person can (§4).
- Agents do establish a baseline, but this spike shows what that baseline costs
  in this repository: about an hour to find the four noise sources of §5.1 and
  to learn that single timings are not enough. Without a tool, each session pays
  that again or skips it. With a tool, the agent runs one command and pastes a
  report into the PR. The tool and the agent complement each other.

### 5.7 Warm-up brings σ under 2 %, but run order still biases timings

Added after review (2026-12-05). Full pipeline, Santa Rosa,
`--warmup 1 --runs 5`, `--prepare 'bna configure reset'`:

| Round                    | Order          | `main` (mean ± σ)         | `pr1318` (mean ± σ)       | hyperfine verdict for `pr1318` |
| ------------------------ | -------------- | ------------------------- | ------------------------- | ------------------------------ |
| First (§5.3), no warm-up | `main` first   | 20.34 ± 0.88 s (CV 4.3 %) | 21.30 ± 1.78 s (CV 8.4 %) | +4.7 %                         |
| Warm-up                  | `main` first   | 21.03 ± 0.34 s (CV 1.6 %) | 19.44 ± 0.29 s (CV 1.5 %) | −7.5 %                         |
| Warm-up, swapped         | `pr1318` first | 19.00 ± 0.03 s            | 19.51 ± 0.18 s (CV 0.9 %) | +2.7 %                         |

A warm-up run per tree divides σ by 3 to 6. But the two trees run the **same**
prepare, import and export code, and the verdict still swings from −7.5 % to
+2.7 % with the order: whichever tree hyperfine runs first is 0.5 to 1.6 s
slower, consistently. hyperfine runs all the runs of one command before the
next, so any drift in the machine or the database over a few minutes lands on
one tree only. The cause of the drift was not investigated.

**Meaning**: `--warmup` is necessary but not enough. A small σ does not make a
full-pipeline comparison right. The tool must at least alternate the order (for
example A-B then B-A, and report both), and should time only the stage under
test (§5.8).

### 5.8 Timing the compute stage alone

Added after review. One run each: `bna import all` takes 10.89 s and
`bna compute` 5.81 s, out of a ~20 s run (prepare 1.8 s, §5.3; export the rest).
On an XS city, compute is under a third of the measured time, so a change in
compute is diluted three times in a full-pipeline timing.

hyperfine can leave prepare and import out: `--prepare` runs before each timed
run (warm-up runs included) and is not timed, so it can do
`bna configure reset && bna import all …`, and the command timed is just
`bna compute …` (§4). Result, `--warmup 1 --runs 5`, `main` first:

| Tree     | Compute wall time, 5 runs (s) | Mean ± σ      | CV    |
| -------- | ----------------------------- | ------------- | ----- |
| `main`   | 5.45, 5.64, 5.43, 5.25, 5.33  | 5.42 ± 0.14 s | 2.7 % |
| `pr1318` | 5.42, 5.47, 5.66, 5.62, 5.72  | 5.58 ± 0.13 s | 2.3 % |

`pr1318` is +2.9 % (+0.16 s, about 1 σ), the same direction and size as the
swapped full-pipeline round (+2.7 %, §5.7). Two runs agreeing are not proof of a
regression, but this is the kind of signal the full-pipeline timing got wrong in
two rounds out of three.

**Meaning**: by default, time only `compute` (optionally `--with-parts` to
narrow it further) and do prepare and import in `--prepare`. Keep the full
pipeline as an option for PRs that change prepare, import or export. Whether the
order bias of §5.7 also affects compute alone was not tested (the compute round
ran `main` first only).

### 5.9 Would fixing #1328 make the case for candidates A and B?

Added after review. #1328 (deterministic exports, recommended in §6) removes the
false positives of §5.2. It does not remove the rest. Measured on Santa Rosa
with `diff <(sort a) <(sort b)`, the best a plain diff can do today:

| Comparison                                                   | Differing lines (sorted `diff`)                                                                                  | Size of the diff |
| ------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------- | ---------------- |
| Two `main` runs, same code (noise only)                      | 1,466 (`neighborhood_ways.geojson` 1,296, `neighborhood_census_blocks.geojson` 170)                              | —                |
| `main` vs `main --city-speed-limit 25` (a real change, §5.5) | 6,800 lines in 12 files (`neighborhood_connected_census_blocks.csv` 5,100, `neighborhood_ways.geojson` 1,296, …) | 1.9 MB           |

With #1328 fixed, the first row drops to 0, so `diff -r` (candidate B) would
correctly answer **"same or not"**: enough for a refactor such as #1318. The
second row does not shrink: each GeoJSON feature is one line, so a changed cell
shows up as a whole changed feature, 1.9 MB of it, with no column names, counts
or link to the scores. The comparator says the same in 20 lines: 375
`ft_seg_stress` cells 3 → 1, 2,496 block pairs newly connected, overall score
18.51 → 36.81 (§5.5). The float noise in `mileage.csv` (§5.1) remains unless the
fix for #1328 also rounds or orders the sums, and v4 → v5 outputs will never be
byte-identical. Fixing #1328 also leaves the timing problems of §5.3, §5.7 and
§5.8 unchanged.

**Meaning**: #1328 makes B viable for one of the four uses (same results for a
refactor), not for intended differences, v5 parity or timing. It is still worth
doing: it makes the comparator simpler (fewer rules) and lets anyone check a
refactor with `diff -r`.

### 5.10 `git worktree` instead of `git archive | tar -x`

Added after review. `git worktree add --detach <scratch>/wt-main main` took
under a second, then `uv sync --frozen --all-packages` 32 s, as for the archived
copy; `bna` ran from it. Its files are identical to the archived copy apart from
`.pyc` files compiled on the first run (another reason for §5.7's warm-up).

The spike used `git archive` only to leave the repository's git state alone
during the experiments. For the tool, `git worktree` is the better choice: one
command, no extraction, objects shared with the repository, any ref (including a
fetched PR), and `git worktree remove` to clean up. Its costs: it writes under
`.git/worktrees/`, and a ref cannot be checked out in two worktrees at once
without `--detach`.

The choice does not settle **which commit** stands for a PR. A PR head built on
an older `main` (like #1318, §4) differs from current `main` by every commit
merged since. Comparing it against current `main` mixes those changes in;
GitHub's `refs/pull/<N>/merge` (the PR merged into its base) or the merge base
avoids that.

## 6. Conclusion & Recommendation

**Conditional Go** (agreed with the team, 2026-12-05).

Agents establishing a baseline does not make the tool redundant. This spike was
that baseline done by hand. It shows that, in this repository, a reliable
baseline needs knowledge an agent does not have: four sources of noise in the
exports (§5.1), several timing runs to see effects under 10 % (§5.3), identical
inputs for both trees, and a way to run without Docker (§5.6). Without a tool,
every session rediscovers this or gets it wrong: a naive comparison gives the
same answer for a refactor and for noise (§5.2). With a tool, the agent or the
person runs one command and pastes the report into the PR. Today, neither open
PR, #1318 or #1107, carries such evidence.

The old idea needs a different shape, though:

- **The results comparison is the core**, timing comes second. Most v4 PRs fix
  the methodology, so a reviewer first needs to know _what_ changed (which
  tables, columns, blocks, scores) and whether anything changed where it should
  not have (§5.4, §5.5). hyperfine stays the timing engine (Candidate C); it
  does not need replacing (Candidate D).
- **Isolated trees, shared inputs**: each ref is materialised in its own
  `git worktree` with its own virtualenv (§5.10), never through `git checkout`
  in the working tree, and all trees read one data directory.
- **Sandbox-friendly**: it drives `bna run` / `bna configure reset` against
  `DATABASE_URL`, so an agent can run it in `just nono-claude-danger` once a
  person has started the database. Docker Compose stays an option, not a
  requirement.

**Conditions**:

1. **A separate workspace member**, `packages/bench` (distribution `bna-bench`,
   package `bna.bench`, console script `bna-bench`), depending on `bna-lib` and
   `bna-cli` like `bna-batch`. It is not added to `bna-cli` unless a good reason
   shows up while specifying it.
2. **The number of runs is configurable.** A results-only comparison needs one
   run per tree, since the comparator handles the noise. A performance
   comparison needs several (at least 3–5 on XS cities, §5.3), with a warm-up
   run per tree (`--warmup 1`), the order of the trees alternated (§5.7), and
   the report gives mean ± σ. By default it times only the compute stage,
   prepare and import being done untimed in hyperfine's `--prepare` (§5.8);
   timing the full pipeline stays an option.
3. **Small, and ready before v4** (mid-January 2027), so the methodology PRs can
   use it. The comparator works on exported files, not on the database, so it
   carries over to v5 and covers 0003's `validate-parity` need (Candidate E) as
   long as v5 keeps the export format, or a mapping is added.
4. **Cities are chosen per comparison**, defaulting to the
   `integration/e2e-cities-XS.csv` corpus. The report says plainly when nothing
   changed, so a PR like #1107 is not mistaken for "verified" on cities that do
   not exercise it (§5.4).

**Also recommended**: a separate, independent v4 PR making the exports
deterministic (#1328; it does not replace the comparator, §5.9): `ORDER BY`
inside the `array((SELECT …))` aggregates (`connectivity/census_blocks.sql:144`,
`connectivity/destinations/*.sql`) and in the exported queries. The comparator
remains needed for `tdg_id`, float rounding and readable reports, but plain
`diff` and checksums would then mostly work too.

**Leftovers**: keep everything as it is. The `bna-bench` mentions in
`specs/0002-uv-workspace` stay accurate as history, and the name is revived. The
`bna-bench` and `timed-bna-batch` branches are left alone.

## 7. Still Open

- **Which comparator rules generalise.** The keys and ignored columns were found
  on two XS US cities. Non-US cities (synthetic blocks, WorldPop) and larger
  cities may add tables or noise sources not seen here. Destination layers need
  keys (§5.5).
- **Geometry comparison.** The prototype compares geometries exactly, which was
  enough here. A v4 → v5 comparison will need a tolerance (0003's NFR-PARITY-2
  allows it).
- **Thresholds for "slower".** How many σ, or what percentage, the report should
  flag. To be set when specifying, ideally from runs on S and M cities.
- **Order bias.** The cause of the drift in §5.7 is unknown, and whether it also
  affects compute-only timings was not tested.
- **Which PR commit to compare** (head, merge ref or merge base, §5.10).
- **#1107 was not exercised.** No city run here contains contraflow or two-way
  painted lanes. A city that does (St. Louis Park, MN, or Washington, DC from
  the corpus, both larger) would make a good acceptance test for the tool.
- **Report output for PRs**: Markdown only, or also JSON for agents and CI.
- **Running it in CI** was not considered. It needs a database and minutes to
  hours per city.

## 8. Remaining Work

In priority order, to settle while specifying with `pfb-spec-new`:

1. Define the comparator's normalisation rules as data (keys, ignored columns,
   set-like columns, tolerance), starting from §4 and §5.1, and its report
   format (per file, per column, scores) and exit codes.
2. Define `bna-bench run`: refs to compare (default baseline `main`), city CSV,
   `--runs` (default 1, results only; more for timing), worktree creation and
   clean-up, which commit stands for a PR, the shared data directory, the stage
   timed (compute by default, full pipeline as an option), and how hyperfine is
   invoked (`--warmup 1`, `-L`, alternated order, `--prepare` with reset and
   import, `--export-json`; note the hyperfine 2.0 JSON layout:
   `measurements[].time_wall_clock.value`).
3. Decide what happens when the database is not reachable, and whether
   `run-with compose` is offered for people outside the sandbox.
4. Add the member to the workspace (paths in `testpaths`, ruff `src`, ty `root`,
   `just test` coverage, `check-wheels`) per `CLAUDE.md`.
5. Separately: the determinism PR (ordered arrays and exports).
6. Pick an acceptance test: one refactor PR (SAME) and one methodology PR on a
   city that exercises it (DIFFERS, localised).
