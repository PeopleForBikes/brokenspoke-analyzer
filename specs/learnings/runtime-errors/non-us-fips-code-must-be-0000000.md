---
title: A non-US city's FIPS code must reach the library as 0000000, not 0
date: 2026-12-13
updated: 2026-12-13
category: runtime-errors
status: active
tags: [fips, non-us, speed-limit, typer, callback, import]
modules:
  [
    packages/cli/src/bna/cli/common.py,
    packages/lib/src/bna/lib/core/ingestor.py,
    packages/lib/src/bna/lib/core/analysis.py,
    packages/lib/src/bna/lib/datastore.py,
    integration/e2e-cities-XS.csv,
  ]
related: [specs/0008-bna-bench/findings.md]
superseded_by:
---

# A non-US city's FIPS code must reach the library as 0000000, not 0

## Context

Running bna-bench at 5f1b585 on the XS end-to-end cities. In
`integration/e2e-cities-XS.csv`, the non-US cities (Orange, Australia, and
Ancienne-Lorette, Canada) have a `fips_code` of `0`, while the pipeline's non-US
code is `DEFAULT_CITY_FIPS_CODE = "0000000"`
(`packages/lib/src/bna/lib/constant.py:23`). Fixed in #1387.

## Symptom

`bna import all … australia orange australia 0` exited 1 with:

```text
ValueError: both state_speed and city_speed are NULL in the residential_speed_limit table
```

The same command with `0000000` exited 0. `bna run` and `bna run-with` did not
fail.

## What Did Not Work

- Treating `0` and `0000000` as the same thing: every check compares strings. It
  only worked by accident in `bna prepare`
  (`packages/cli/src/bna/cli/prepare.py:56-60`) and `bna run-with`
  (`packages/cli/src/bna/cli/run_with.py:150-155`), which overwrite the code of
  any non-US city with `DEFAULT_CITY_FIPS_CODE`. That is why `bna run` worked
  with `0`. `bna import` has no such reset and passes the code as given.

## Root Cause

`bna prepare` writes the non-US city speed limit to `city_fips_speed.csv` under
the code `{0:07}`, i.e. `0000000`
(`packages/lib/src/bna/lib/core/analysis.py:245-247`). The import looks the city
speed up with an exact string match, `WHERE fips_code_city = '{city_fips}'`
(`packages/lib/src/bna/lib/core/ingestor.py:293`), so `0` finds no row. Non-US
cities have no state speed either, so the residential speed limit falls through
to the `ValueError` (`packages/lib/src/bna/lib/core/ingestor.py:392-395`).

`prepare` has long written `0000000`, but until #1360 the non-US code was
`DEFAULT_CITY_FIPS_CODE = "0"`: the lookup missed the row for every non-US city
and the import silently stored no city speed limit (finding 1.7 of
`specs/0008-bna-bench/findings.md`). #1360 changed the constant to `0000000`, so
the CLI's own default matches the row, but a `0` typed on the command line or
read from `integration/*.csv` still misses it. #1354 turned the missing speed
limit into the `ValueError` above.

`packages/lib/src/bna/lib/datastore.py:709` also compares the code with
`DEFAULT_CITY_FIPS_CODE` as a string, so a `0` reaching it would take the US
branch there.

## Solution

Normalize once, at the CLI boundary. The shared `FIPSCode` argument runs
`normalize_fips_code` as a Typer callback
(`packages/cli/src/bna/cli/common.py:41-74`, wired at line 145): it left-pads
the code with zeros to 7 digits and refuses with `typer.BadParameter` anything
that is not 1 to 7 ASCII digits:

```python
if not re.fullmatch(r"[0-9]{1,7}", value):
    raise typer.BadParameter(f"FIPS code must be at most 7 digits, got {value!r}")
return value.zfill(7)
```

`prepare`, `import all`, `import osm`, `run` and `run-with compose` all use
`FIPSCode`, so `0` reaches the library as `0000000`. The CSV files under
`integration/` keep `0`.

## Prevention

- The library (`bna.lib`) does **not** normalize: code that calls it directly
  (scripts, notebooks, other members) must pass the 7-digit form, i.e.
  `constant.DEFAULT_CITY_FIPS_CODE` for a non-US city.
- A new CLI command taking a FIPS code should use `common.FIPSCode` rather than
  a plain `str` argument, so that it gets the padding.
- Use `[0-9]`, not `str.isdigit()`, to validate codes: `isdigit()` also accepts
  characters such as `²` and Arabic-Indic digits.
- `packages/cli/tests/test_importer.py` has the regression test
  `test_import_all_pads_the_fips_code_of_a_non_us_city`, and
  `packages/cli/tests/test_common.py` covers the padding and the refusals.
