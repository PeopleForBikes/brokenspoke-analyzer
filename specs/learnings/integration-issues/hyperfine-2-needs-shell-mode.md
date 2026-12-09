---
title: hyperfine 2.0 refuses unquoted shell syntax unless given -S or -N
date: 2026-12-06
updated: 2026-12-06
category: integration-issues
status: active
tags: [hyperfine, benchmark, timing, shell, shlex]
modules: [hyperfine, packages/bench/src/bna/bench/timing.py]
spec: specs/0008-bna-bench
related: [specs/0008-bna-bench/findings.md]
superseded_by:
---

# hyperfine 2.0 refuses unquoted shell syntax unless given -S or -N

## Context

`bna-bench run --timing` times both trees with hyperfine when it is installed
(`specs/0008-bna-bench/`). The compute stage is one process; the
`--full-pipeline` stage is a chain of `bna` commands joined with `&&`
(`packages/bench/src/bna/bench/timing.py:112`). Anyone timing a `bna` command or
a `just` recipe by hand with hyperfine 2 meets the same rules.

## Symptom

hyperfine 2.0.0 stops before the first run when the command holds shell syntax:

```text
Error: Command 'sleep 0.01 && true' contains unquoted shell syntax ('&&').
Explicitly choose how to execute it:
  -S / --shell=default  Interpret shell syntax.
  -N / --shell=none     Run directly, passing '&&' as a literal argument.
```

## What Did Not Work

- `-S default`: `-S` takes no value, so `default` becomes the benchmarked
  command, which fails with
  `Command 'default' terminated with non-zero exit code 127`.

## Root Cause

hyperfine 2.0 no longer picks a shell mode silently when the command looks like
shell code: the caller has to say whether a shell interprets it (`-S`, short for
`--shell=default`) or whether the command runs directly (`-N`, short for
`--shell=none`). `--prepare` always goes through the shell, whatever the mode,
so a `bna configure reset && bna import all …` preparation works even with `-N`.

## Solution

Choose the mode from the shape of the command
(`packages/bench/src/bna/bench/timing.py:160`, `HyperfineTimer.arguments`):

```python
mode, command = (
    ("-S", job.command)  # a shell string, already quoted
    if isinstance(job.command, str)
    else ("-N", shlex.join(job.command))  # one process, an argument list
)
```

With `-N`, hyperfine splits the command itself, and arguments quoted with
`shlex.join` keep their spaces and accents (`'cañon city'` stays one argument).
Build a shell string with `shlex.join` for each command too, as `timing.shell`
does (`timing.py:112`), so a city name never breaks the chain.

By hand:

```bash
hyperfine -N "bna compute 'santa rosa' …"                 # one process
hyperfine -S "bna configure reset && bna compute …"       # a chain
hyperfine -N --prepare "bna configure reset && bna import all …" "bna compute …"
```

## Prevention

Always pass `-S` or `-N` explicitly to hyperfine 2, and check a new invocation
by hand once with a failing command before scripting it.
`packages/bench/tests/test_timing.py` checks the arguments built for both kinds
of job. Revisit if hyperfine changes the meaning of `-S` or `-N`.
