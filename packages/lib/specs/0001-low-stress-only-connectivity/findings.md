# Findings: Connect census blocks only through a low-stress route

Everything non-obvious learned while implementing this feature. The evidence
behind the design itself is in `spike.md`.

Status: complete for tasks 1-9 (pull request #1396).

## 1. Library and tooling traps

### 1.1 `just ci` also lints files that Git ignores

`lint-md` globs `**/*.md` and `lint-python` runs `isort --check .` (`justfile`),
so both read personal files under the ignored `results/` folder. A failure there
says nothing about the branch.

**Caught by**: `just ci` failing on `results/city-ratings-2027-checklist.md`,
then on `results/bus-stop-test/transit_rescore.py`. Neither is tracked.

**Cost**: `just ci` stops at its first failing recipe, so nothing after it runs.
The remaining recipes had to be run one by one, with the two linters given only
the tracked files (`git ls-files`).

## 2. Method: what actually worked

### 2.1 Bring the branch up to date with `main` before `bna-bench run`

`bna-bench run` compares the branch with the tip of `main`, not with the commit
the branch started from. When the branch is behind, the differences include
`main`'s other changes.

**Caught by**: comparing the branches before handing over task 6. The code
branch lacked `main`'s later changes to the import step (#1388, #1390).

**Corrected (2026-12-17)**: the acceptance runs of task 6 were not affected.
They ran before the merge, while the local `main` was still at `f147fa0`, the
commit the code branch started from. So their reports compare `f147fa0` with
`7c271a5`, and differ only by this change. The rule matters again once the local
`main` moves on, as it had for the timed run (`5cef150` against `40f2ebb`).

### 2.2 Run the connectivity step on a copy of a finished database

The SQL has no database tests, but the step can be checked in seconds on a
database left by an earlier analysis:

1. Copy it: `CREATE DATABASE tmp_city TEMPLATE city`.
2. In the copy, drop `neighborhood_census_blocks.reachable_blocks`, which
   `census_blocks.sql` adds without dropping it first.
3. Call `bna.lib.core.compute.connectivity()` on the copy, run the check queries
   of `design.md`, then drop the copy.

On the spike's databases, the connectivity step took about 1 s per city. All the
check queries returned 0, and no block gained a road. The overall scores equal
the spike's D2 scores (spike §5.7):

| City         | Overall score | Spike's D2 |
| ------------ | ------------: | ---------: |
| Earlysville  |         70.32 |      70.32 |
| Kent Narrows |         79.24 |      79.24 |

This doesn't replace task 6, which compares with `main` on fresh inputs and
covers the two control cities.

### 2.3 Check the properties on the exports when the database has moved on

A `bna-bench` run leaves only the last analysed ref's tables in the database.
After a timed run, or once the next city has started, the branch's tables are
gone. Check queries run then test the wrong ref: on the morning after the timed
Bend run, the database held `main`'s tables, and properties 1 and 2 failed
(1,068 free connections, 3 pairs over the detour ratio). Those are `main`'s
pairs, not the branch's.

Each run folder keeps both refs' exports under
`<run>/<city>/{baseline,candidate}/`, and they hold everything the checks need:
`neighborhood_connected_census_blocks.csv` (the pairs),
`neighborhood_census_blocks.geojson` (`road_ids`) and
`neighborhood_ways.geojson` (`ft_seg_stress`, `tf_seg_stress`). A short Python
script over the candidate exports runs properties 1, 2, 3 and 6 for any run, at
any time, and also gives both refs' scores and low-stress pair counts. It
replaces the design's check queries for these four properties, testing the same
conditions on the exported tables:

- Property 1 (no free connection): a low-stress pair of two different blocks
  with a cost of 0 must share a low-stress road.
- Property 2 (detour ratio): a low-stress pair of two different blocks has both
  costs, and `low_stress_cost <= 1.25 * high_stress_cost`.
- Property 3 (self-pairs): every pair of a block with itself is low stress.
- Property 6 (blocks with no road): a block with empty `road_ids` is in no pair.

Run it as `python check_exports.py <run folder>`; each property's `count` must
be 0. This is the script used for §3:

```python
"""Check spec 0001's correctness properties on one bna-bench run's exports."""

import csv
import json
import pathlib
import sys

run = pathlib.Path(sys.argv[1])
city = next(p for p in run.iterdir() if p.is_dir())


def truthy(v):
    return v in ("t", "true", "True", "1")


def num(v):
    return None if v in ("", None) else float(v)


def load(side):
    d = city / side
    ways = json.loads((d / "neighborhood_ways.geojson").read_text())["features"]
    low = {
        f["properties"]["road_id"]
        for f in ways
        if 1
        in (f["properties"].get("ft_seg_stress"), f["properties"].get("tf_seg_stress"))
    }
    blocks = {
        f["properties"]["geoid20"]: set(f["properties"]["road_ids"] or [])
        for f in json.loads(
            (d / "neighborhood_census_blocks.geojson").read_text()
        )["features"]
    }
    pairs = list(csv.DictReader(open(d / "neighborhood_connected_census_blocks.csv")))
    score = next(
        r["score_normalized"]
        for r in csv.DictReader(open(d / "neighborhood_overall_scores.csv"))
        if r["score_id"] == "overall_score"
    )
    return low, blocks, pairs, score


s, t = "source_blockid20", "target_blockid20"
out = {"city": city.name}
for side in ("baseline", "candidate"):
    low, blocks, pairs, score = load(side)
    ls = [p for p in pairs if truthy(p["low_stress"])]
    out[side] = {"overall": score, "pairs": len(pairs), "low_stress_pairs": len(ls)}
    if side == "candidate":
        out["p1_free"] = [
            (p[s], p[t])
            for p in ls
            if p[s] != p[t]
            and num(p["low_stress_cost"]) == 0
            and not (blocks[p[s]] & blocks[p[t]] & low)
        ]
        out["p2_detour"] = [
            (p[s], p[t], p["low_stress_cost"], p["high_stress_cost"])
            for p in ls
            if p[s] != p[t]
            and (
                num(p["low_stress_cost"]) is None
                or num(p["high_stress_cost"]) is None
                or num(p["low_stress_cost"]) > 1.25 * num(p["high_stress_cost"])
            )
        ]
        out["p3_self"] = [p[s] for p in pairs if p[s] == p[t] and not truthy(p["low_stress"])]
        empty = {g for g, r in blocks.items() if not r}
        out["p6_no_road"] = [(p[s], p[t]) for p in pairs if p[s] in empty or p[t] in empty]
        out["empty_blocks"] = len(empty)
for k in ("p1_free", "p2_detour", "p3_self", "p6_no_road"):
    v = out[k]
    out[k] = {"count": len(v), "examples": v[:5]}
print(json.dumps(out))
```

## 3. Results on real cities (tasks 6 and 7)

`bna-bench run --runs 1`, `f147fa0` against `7c271a5`, on fresh inputs, checked
from the candidate exports (§2.3). Every check returned 0 in every city:

| City         | Overall `main` → branch | Low-stress pairs `main` → branch | Pairs `main` → branch | Blocks with no road |
| ------------ | ----------------------: | -------------------------------: | --------------------: | ------------------: |
| Earlysville  |  95.63 → 70.32 (−25.31) |                          17 → 13 |               25 → 25 |                   0 |
| Kent Narrows |  97.42 → 79.24 (−18.18) |                         119 → 76 |             159 → 159 |                   2 |
| Bend         |   35.56 → 34.57 (−0.99) |                105,116 → 103,768 |     532,492 → 531,163 |                  72 |
| Pittsburgh   |   35.05 → 34.53 (−0.52) |                791,889 → 774,897 | 4,824,368 → 4,764,054 |                  47 |

- The two control cities move by less than 1.5 points (Requirement 6.5). All
  four results equal the spike's D2 numbers (spike §5.7, §5.8, §5.10).
- The timed Bend run's candidate exports (`40f2ebb`, after the merge with
  `main`) give the same Bend numbers and pass the same checks.
- Blocks with no road appear in no pair (property 6). Most predate this change
  (design, "Blocks with no road"). Compared with `main`'s exports, the branch
  adds 0 in Earlysville and Kent Narrows, 1 in Bend (as the design expected) and
  13 in Pittsburgh, and no block gains a road it lacked on `main`.
- The low-stress search starts from a block's roads with
  `ft_seg_stress = 1 OR tf_seg_stress = 1` (`block_verts.sql`). No way in the
  four cities has both stresses NULL (546, 197, 20,386 and 61,278 ways), so no
  road is left out of that start because of a missing stress.

**Run time** (task 7, Bend, `5cef150` against `40f2ebb`, compute stage, built-in
timer, 2 runs after 1 warm-up per order):

| Order | `main`          | Branch          | Change |
| ----- | --------------- | --------------- | -----: |
| A-B   | 275.33 ± 0.08 s | 275.42 ± 0.70 s |  +0.0% |
| B-A   | 277.98 ± 3.46 s | 275.82 ± 1.65 s |  −0.8% |

No measurable difference on Bend. On Pittsburgh, the spike timed D2's
connectivity step at 1,595 s (spike §5.10), but not `main`'s.

The only step that does more work is the new road rule in `census_blocks.sql`:
the other changes leave the searches with fewer starting roads. Run twice on a
copy of the spike's Pittsburgh database, `main`'s script took 5 s and 3 s, and
the branch's 6 s and 5 s (157,835 block roads → 156,504). That's a few seconds
in an analysis of over an hour.

**Pittsburgh's acceptance run is not a timing.** In its logs, the branch's
import and compute took 4 h 02 min, against 1 h 16 min for `main`. Grace had to
shut the computer down during the branch's run, so the gap measures the
shutdown, not the change.
