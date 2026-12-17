# Findings: Connect census blocks only through a low-stress route

Everything non-obvious learned while implementing this feature. The evidence
behind the design itself is in `spike.md`.

Status: complete for tasks 1-5; the checks on real cities (task 6) and the
timing (task 7) are still to run.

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
