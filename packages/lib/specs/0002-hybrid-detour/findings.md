# Findings: Hybrid detour rule for low-stress connections

Everything non-obvious learned while implementing this feature: behavior that
looks like a bug unless you know it is deliberate, traps in the libraries and
tools, and what worked. Each entry says what the rule is, how it was caught, and
what it cost.

Status: complete for tasks 1-4; tasks 5-7 (checks on real cities, CHANGELOG,
pull request) are still to do.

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

## 3. Method — what actually worked

None yet.
