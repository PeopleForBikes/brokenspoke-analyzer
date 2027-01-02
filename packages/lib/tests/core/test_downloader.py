"""Guard how the analyzer creates its HTTP sessions.

``bna.lib.core.downloader.create_session`` is the only place allowed to build
an ``aiohttp.ClientSession``: it trusts the environment, so downloads go
through the proxies set in ``HTTP_PROXY``/``HTTPS_PROXY``. A session built
anywhere else would silently connect directly, which sandboxes such as nono
and corporate networks block.

It also bounds every request by timeouts that let a long download finish as
long as it keeps receiving data, and fail once it stalls.
"""

import asyncio
import pathlib
import re
lazy from collections.abc import AsyncIterator

import aiohttp
import pytest
import pytest_asyncio
from aiohttp import web

from bna.lib.core import downloader

# packages/lib/tests/core/test_downloader.py -> packages/lib -> repository root.
LIB_MEMBER_DIR = pathlib.Path(__file__).resolve().parents[2]
REPOSITORY_ROOT = LIB_MEMBER_DIR.parents[1]
SESSION_FACTORY = LIB_MEMBER_DIR / "src" / "bna" / "lib" / "core" / "downloader.py"
CLIENT_SESSION_CALL = re.compile(r"\bClientSession\(")


def test_sessions_only_come_from_create_session() -> None:
    """Ensure no member builds an ``aiohttp.ClientSession`` directly."""
    offenders = sorted(
        str(path.relative_to(REPOSITORY_ROOT))
        for path in REPOSITORY_ROOT.glob("packages/*/src/**/*.py")
        if path != SESSION_FACTORY
        and CLIENT_SESSION_CALL.search(path.read_text(encoding="utf-8"))
    )
    message = (
        "use bna.lib.core.downloader.create_session() instead of "
        f"aiohttp.ClientSession() in: {', '.join(offenders)}"
    )
    assert not offenders, message


@pytest.mark.asyncio
async def test_session_has_no_total_timeout() -> None:
    """Ensure a long download is not cut off by a total duration."""
    async with downloader.create_session() as session:
        timeout = session.timeout

    assert timeout.total is None
    assert timeout.connect == downloader.DOWNLOAD_SETUP_TIMEOUT
    assert timeout.sock_connect == downloader.DOWNLOAD_CONNECT_TIMEOUT
    assert timeout.sock_read == downloader.DOWNLOAD_READ_TIMEOUT


@pytest_asyncio.fixture
async def stalled_server_url() -> AsyncIterator[str]:
    """
    Serve a response that sends its headers and part of its body, then stalls.

    Skips the test where direct connections to the local server are not
    permitted, such as in the nono sandbox, which only lets traffic out
    through its proxy, while ``NO_PROXY`` keeps ``127.0.0.1`` off the proxy.

    Yields:
        The URL of the stalled response.
    """
    release = asyncio.Event()

    async def stall(request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(headers={"Content-Length": "1024"})
        await response.prepare(request)
        await response.write(b"partial")
        await release.wait()
        return response

    app = web.Application()
    app.router.add_get("/extract.osm.pbf", stall)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    try:
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", port)
        except PermissionError:
            pytest.skip("direct connections to 127.0.0.1 are not permitted here")
        writer.close()
        await writer.wait_closed()
        yield f"http://127.0.0.1:{port}/extract.osm.pbf"
    finally:
        release.set()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_stalled_read_times_out(
    stalled_server_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Ensure a download that stops receiving data still fails.

    The read timeout is shortened so the test takes a fraction of a second.
    Without a read timeout, the read would hang until the outer five-second
    limit fails the test.
    """
    monkeypatch.setattr(downloader, "DOWNLOAD_READ_TIMEOUT", 0.2)

    async with (
        asyncio.timeout(5),
        downloader.create_session() as session,
        session.get(stalled_server_url) as response,
    ):
        with pytest.raises(aiohttp.SocketTimeoutError):
            await response.read()


@pytest_asyncio.fixture
async def silent_proxy_url() -> AsyncIterator[str]:
    """
    Serve a proxy that accepts connections but never answers.

    Skips the test where direct connections to the local server are not
    permitted, such as in the nono sandbox.

    Yields:
        The URL of the silent proxy.
    """
    release = asyncio.Event()

    async def ignore(
        _reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        await release.wait()
        writer.close()

    server = await asyncio.start_server(ignore, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", port)
        except PermissionError:
            pytest.skip("direct connections to 127.0.0.1 are not permitted here")
        writer.close()
        await writer.wait_closed()
        yield f"http://127.0.0.1:{port}"
    finally:
        release.set()
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_silent_proxy_times_out(
    silent_proxy_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Ensure a proxy that never answers the ``CONNECT`` request still fails.

    aiohttp reads the proxy's reply without the read timeout, so only the
    setup timeout bounds it. That timeout is shortened so the test takes a
    fraction of a second. Without it, the request would hang until the outer
    five-second limit fails the test.
    """
    monkeypatch.setattr(downloader, "DOWNLOAD_SETUP_TIMEOUT", 0.2)

    async with asyncio.timeout(5), downloader.create_session() as session:
        with pytest.raises(aiohttp.ConnectionTimeoutError):
            await session.get(
                "https://download.example.invalid/extract.osm.pbf",
                proxy=silent_proxy_url,
            )
