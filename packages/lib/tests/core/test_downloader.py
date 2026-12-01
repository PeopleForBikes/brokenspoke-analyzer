"""Guard how the analyzer creates its HTTP sessions.

``bna.lib.core.downloader.create_session`` is the only place allowed to build
an ``aiohttp.ClientSession``: it trusts the environment, so downloads go
through the proxies set in ``HTTP_PROXY``/``HTTPS_PROXY``. A session built
anywhere else would silently connect directly, which sandboxes such as nono
and corporate networks block.
"""

import pathlib
import re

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
