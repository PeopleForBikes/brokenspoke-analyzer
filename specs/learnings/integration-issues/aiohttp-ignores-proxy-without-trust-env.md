---
title: aiohttp ignores proxy settings unless the session trusts the environment
date: 2026-12-01
updated: 2026-12-17
category: integration-issues
status: active
tags: [aiohttp, proxy, trust-env, netrc, nono, sandbox]
modules:
  [
    packages/lib/src/bna/lib/core/downloader.py,
    packages/lib/src/bna/lib/core/ingestor.py,
    packages/cache-warmer/src/bna/cache_warmer/main.py,
    packages/lib/tests/core/test_downloader.py,
  ]
related:
  [specs/learnings/test-failures/local-http-server-unreachable-in-nono.md]
superseded_by:
---

# aiohttp ignores proxy settings unless the session trusts the environment

## Context

Running the README examples (`uv run bna prepare …`,
`uv run bna run-with compose …`) inside the nono sandbox. Its network filtering
sends all traffic through a local proxy set in `HTTP_PROXY`/`HTTPS_PROXY`, and
blocks any direct outbound connection.

## Symptom

Every download failed, even from hosts on the sandbox allowlist:

```text
ClientConnectorError: Cannot connect to host download.geofabrik.de:443
ssl:default [Operation not permitted]
```

The traceback goes through `aiohttp/connector.py` `_create_direct_connection`:
aiohttp never tried the proxy. The city boundary step, which goes through osmnx,
worked in the same run.

## What Did Not Work

- Adding the hosts to the sandbox allowlist (`nono run --allow-domain …`): the
  allowlist is enforced by the proxy, and aiohttp did not use the proxy.

## Root Cause

`aiohttp.ClientSession` defaults to `trust_env=False` (aiohttp 3.14.5,
`aiohttp/client.py:355`), so it ignores the proxy environment variables. The
analyzer built its sessions with `aiohttp.ClientSession()` in three places
(`downloader.create_session`, the LODES year detection in `ingestor.py` and the
cache warmer). `requests`, which osmnx uses (`osmnx/_http.py:207`), trusts the
environment by default (`requests/sessions.py:492`). This explains why only the
boundary step worked.

`trust_env=True` turns on two behaviors together, and they cannot be enabled
separately:

- Proxies: `HTTP_PROXY`, `HTTPS_PROXY` and `NO_PROXY` (`aiohttp/client.py:813`,
  through `urllib.request.getproxies()` at `aiohttp/helpers.py:301`). On macOS,
  when no variable is set, `getproxies()` falls back to the system proxy
  settings.
- `.netrc` credentials: when a request has no explicit auth, aiohttp looks up
  the host in `~/.netrc` (or `$NETRC`) and sends what it finds as Basic auth
  (`aiohttp/client.py:776`, `aiohttp/helpers.py:278`). Python's
  `netrc.authenticators` returns the `default` entry for any host not listed, so
  a `default` entry is sent to **every** host the analyzer downloads from.
  aiohttp drops the credentials on a redirect to another origin
  (`aiohttp/client.py:1028`), then looks them up again for the new host.

## Solution

Team decision (2026-12-01): trust the environment. It is the usual behavior
(`requests`, `curl` and `uv` all honor proxy variables) and the analyzer already
did it for osmnx. Without it, the analyzer cannot run behind a corporate proxy
or in a filtering sandbox. The `.netrc` side effect was accepted knowingly. The
analyzer only downloads public data, so nobody should have a `.netrc` entry for
those hosts, but a `default` entry would leak.

- `create_session()` builds the session with `trust_env=True`
  (`packages/lib/src/bna/lib/core/downloader.py:43`), and its doctest checks
  `session.trust_env`.
- The ingestor (`packages/lib/src/bna/lib/core/ingestor.py:270`) and the cache
  warmer (`packages/cache-warmer/src/bna/cache_warmer/main.py:84`) now use
  `downloader.create_session()` instead of building their own session.

An environment with no proxy variables, no macOS system proxy and no `.netrc`
behaves exactly as before. The production environments were not checked for
these when this was written.

Rejected: reading the proxies ourselves with `urllib.request.getproxies()` and
passing `proxy=` on each request. It avoids `.netrc`, but means reimplementing
`NO_PROXY` handling (`urllib.request.proxy_bypass`) at every call site.

## Prevention

- `packages/lib/tests/core/test_downloader.py:20` fails if any member's `src`
  calls `ClientSession(` outside `downloader.py`. Always get a session from
  `bna.lib.core.downloader.create_session()`.
- When a download fails with `[Operation not permitted]` inside a sandbox, check
  the traceback for `_create_direct_connection` before touching the allowlist.
- Revisit if aiohttp lets proxy and `.netrc` support be enabled separately, or
  if the analyzer ever downloads from a host that needs credentials.
