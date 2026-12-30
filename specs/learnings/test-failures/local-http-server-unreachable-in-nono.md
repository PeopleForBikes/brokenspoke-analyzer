---
title: Tests that connect to a local HTTP server fail in the nono sandbox
date: 2026-12-17
updated: 2026-12-30
category: test-failures
status: active
tags: [nono, sandbox, no-proxy, localhost, aiohttp, pytest]
modules:
  [
    packages/lib/tests/core/test_downloader.py,
    packages/lib/src/bna/lib/core/downloader.py,
  ]
related:
  [
    specs/learnings/integration-issues/aiohttp-ignores-proxy-without-trust-env.md,
  ]
superseded_by:
---

# Tests that connect to a local HTTP server fail in the nono sandbox

## Context

Writing a regression test for #1399 (downloads capped at 5 minutes): a local
`aiohttp.web` server on `127.0.0.1` sends part of a response and then stalls,
and the test reads it through a session from `downloader.create_session()` to
check that the read timeout fires. `just ci` runs inside the nono sandbox.

## Symptom

The server starts (binding a port on `127.0.0.1` is permitted), but the client
cannot reach it:

```text
aiohttp.client_exceptions.ClientConnectorError: Cannot connect to host
127.0.0.1:62575 ssl:default [Operation not permitted]
```

Underneath, `asyncio/selector_events.py` raises
`PermissionError: [Errno 1] Operation not permitted`.
`nono why --self --host 127.0.0.1 --port <port>` answers `ALLOWED` ("would be
allowed via proxy").

## What Did Not Work

- Reading `nono why` as "the connection is allowed": it only describes the
  connection through the proxy, which this request never used.

## Root Cause

Two settings combine:

- nono lets traffic out only through its proxy and blocks direct outbound
  connections, including to `127.0.0.1`. The sandboxed session exports
  `HTTP_PROXY`/`HTTPS_PROXY` and `NO_PROXY=localhost,127.0.0.1` (observed in the
  environment on 2026-12-17; where nono takes the `NO_PROXY` value from was not
  checked).
- `create_session()` trusts the environment
  (`packages/lib/src/bna/lib/core/downloader.py:78`), so aiohttp honors
  `NO_PROXY`: `get_env_proxy_for_url()` returns no proxy for a host that
  `urllib.request.proxy_bypass()` matches (aiohttp 3.14.5,
  `aiohttp/helpers.py:324-326`, called from `aiohttp/client.py:816`). The
  request to `127.0.0.1` goes direct, and nono denies it.

With `NO_PROXY` and `no_proxy` emptied, the same test goes through the proxy,
which reaches the local server, and passes. Outside the sandbox (CI), no proxy
is set and the direct connection is expected to work: not verified when this was
written, before the first CI run of #1399's pull request.

## Solution

Team decision (2026-12-17): skip such a test where the direct connection is not
permitted, rather than clearing `NO_PROXY` in the test (which would break for
someone behind a proxy that cannot reach their own `localhost`). The test still
runs in CI.

The fixture probes a direct connection before yielding the URL, and skips only
on `PermissionError`, so a refused connection anywhere else still fails the test
(`packages/lib/tests/core/test_downloader.py:88-93`):

```python
try:
    _, writer = await asyncio.open_connection("127.0.0.1", port)
except PermissionError:
    pytest.skip("direct connections to 127.0.0.1 are not permitted here")
writer.close()
await writer.wait_closed()
```

In the sandbox, `just ci` then reports two skipped tests:
`test_stalled_read_times_out` and `test_silent_proxy_times_out`. To exercise the
stalled read there by hand, run it with `NO_PROXY= no_proxy=` and without the
probe, so it goes through the proxy. This does not work for the silent proxy:
the test connects directly to its own proxy on `127.0.0.1`, whatever `NO_PROXY`
says, so run it outside the sandbox.

## Prevention

- Any new test that serves HTTP on `127.0.0.1` and calls it through
  `create_session()` (or any client that honors `NO_PROXY`) needs the same
  probe-and-skip, or it fails every sandboxed `just ci`.
- When a local connection fails with `[Operation not permitted]` in the sandbox,
  check `NO_PROXY` before touching the nono profile.
- Revisit if the team profile lets sandboxed processes connect to `127.0.0.1`
  directly, or stops exporting it in `NO_PROXY`.
