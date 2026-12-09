---
title: Two exports only compare when they were made from the same input files
date: 2026-12-06
updated: 2026-12-06
category: data-issues
status: active
tags: [inputs, osm-extract, cache, comparison, results, reproducibility]
modules:
  [
    packages/lib/src/bna/lib/datastore.py,
    packages/lib/src/bna/lib/core/datasource.py,
    packages/bench,
    integration,
  ]
spec: specs/0008-bna-bench
related: [specs/0008-bna-bench/findings.md]
superseded_by:
---

# Two exports only compare when they were made from the same input files

## Context

Comparing the results of two analyses: a branch against `main`, a bench export
against one made with `bna run`, v4 against v5, or an end-to-end run against an
earlier one. During acceptance task 15.2 of `specs/0008-bna-bench/`, the export
of `bna run` in the repository was compared with the export of `bna-bench run`
for Santa Rosa, NM, both built from the same code.

## Symptom

`bna-bench compare` reported 12 files `DIFFERS` with no code difference at all,
for example `neighborhood_ways.geojson` going from 648 to 668 rows. `bna run`
had read a New Mexico OSM extract downloaded on 1 December (133 MB); the bench
read one downloaded on 5 December (137 MB).

## What Did Not Work

- Reading the difference as a code change: both sides ran the same commit.

## Root Cause

An input's date is the date it first landed in a folder, and nothing refreshes
it:

- The cache path of the OSM extract carries no date:
  `osm/<region>-latest.osm.pbf`
  (`packages/lib/src/bna/lib/core/datasource.py:90`, `subpath`, and `:362`,
  `urls`). `fetch_to_cache` downloads only when that path is missing
  (`packages/lib/src/bna/lib/datastore.py:261`).
- `copy_to_store` copies a file into the data folder only when the data folder
  lacks it (`datastore.py:204`).

So every data folder keeps the copy it got first: `bna run` reads `./data`
(`packages/cli/src/bna/cli/common.py:33`), filled whenever that city was first
run there, while `bna-bench` reads `<work-dir>/inputs/<years>`
(`packages/bench/src/bna/bench/pipeline.py:61`, `shared_data_dir`), filled from
the cache on its first run. The same holds for any two machines, or for one
machine before and after `bna cache clean`. Geofabrik's `-latest` extracts
change daily, so two folders filled a few days apart hold different networks.

## Solution

Run both sides on the same data folder. Within one `bna-bench run` this is built
in: both trees read the one folder prepared once (Correctness Property 8 of the
spec). To compare with an export made elsewhere, give `bna run` a copy of the
other side's inputs; `bna prepare` keeps the files already there. It adds the
city slug to `--data-dir` itself (`packages/cli/src/bna/cli/prepare.py:108`), so
copy the slug folder, not its contents:

```bash
mkdir -p bench-inputs
cp -R <work-dir>/inputs/default/<city-slug> bench-inputs/
uv run bna run … --data-dir bench-inputs
uv run bna-bench compare <bench-export> <bna-run-export>
```

With the bench's inputs, `bna run` exported exactly what the bench did: every
file `SAME`.

## Prevention

Before reading a difference between exports made in different places, check that
their inputs match. The `.md5` file downloaded next to each OSM extract is the
quickest check:

```bash
cmp data/<city-slug>/<region>-latest.osm.pbf.md5 \
  <work-dir>/inputs/default/<city-slug>/<region>-latest.osm.pbf.md5
```

To compare on fresh inputs, empty both the data folder and the cache
(`bna cache clean`), since a fresh data folder is otherwise filled from the
cached copy. Revisit when the inputs carry their date or version in their path,
or when v5 replaces the download pipeline.
