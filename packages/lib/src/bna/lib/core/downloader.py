"""Define functions used to download files."""

import re

import yarl
from bs4 import BeautifulSoup
from loguru import logger
lazy import aiohttp

PFB_PUBLIC_DOCUMENTS_URL = "https://s3.amazonaws.com/pfb-public-documents"
TIGER_URL = "https://www2.census.gov/geo/tiger"
CHUNK_SIZE = 65536
LODES_URL = "https://lehd.ces.census.gov/data/lodes/LODES8"
# Timeouts of every request, in seconds. See `create_session()`.
DOWNLOAD_SETUP_TIMEOUT = 120
DOWNLOAD_CONNECT_TIMEOUT = 30
DOWNLOAD_READ_TIMEOUT = 60


def create_session() -> aiohttp.ClientSession:
    """
    Create the HTTP session used to download the inputs of an analysis.

    Use it as an asynchronous context manager, which closes it on exit.

    The session trusts the environment, like ``requests`` does by default: it
    goes through the proxies set in ``HTTP_PROXY``, ``HTTPS_PROXY`` and
    ``NO_PROXY`` (or the system proxy settings on macOS), which is how
    filtering sandboxes and corporate networks route traffic. As a side
    effect, it also sends the credentials that ``~/.netrc`` (or ``$NETRC``)
    holds for a host, including its ``default`` entry, to that host.

    Each request of the session times out:

    - after ``DOWNLOAD_SETUP_TIMEOUT`` (120 s) without a ready connection,
      which covers the DNS resolution, the proxy ``CONNECT`` handshake and the
      TLS handshake as well;
    - after ``DOWNLOAD_CONNECT_TIMEOUT`` (30 s) without a TCP connection;
    - after ``DOWNLOAD_READ_TIMEOUT`` (60 s) without receiving any data.

    It has no total timeout. aiohttp's total covers the whole request,
    reading the body included, so any total (its default is 5 minutes) would
    cut off a large OSM extract on a slow enough connection while it is still
    receiving data. A hung resolver or proxy, a dead connection or a stalled
    download is caught by the three timeouts above instead.

    Every HTTP session of the analyzer must come from this function, so they
    all behave the same.

    Returns:
        A new HTTP client session.

    Examples:
        >>> import asyncio
        >>> async def is_open_and_trusts_env() -> bool:
        ...     async with create_session() as session:
        ...         return not session.closed and session.trust_env
        >>> asyncio.run(is_open_and_trusts_env())
        True
        >>> async def timeout() -> aiohttp.ClientTimeout:
        ...     async with create_session() as session:
        ...         return session.timeout
        >>> t = asyncio.run(timeout())
        >>> (t.total, t.connect, t.sock_connect, t.sock_read) == (
        ...     None,
        ...     DOWNLOAD_SETUP_TIMEOUT,
        ...     DOWNLOAD_CONNECT_TIMEOUT,
        ...     DOWNLOAD_READ_TIMEOUT,
        ... )
        True
    """
    timeout = aiohttp.ClientTimeout(
        total=None,
        connect=DOWNLOAD_SETUP_TIMEOUT,
        sock_connect=DOWNLOAD_CONNECT_TIMEOUT,
        sock_read=DOWNLOAD_READ_TIMEOUT,
    )
    return aiohttp.ClientSession(trust_env=True, timeout=timeout)


async def fetch_text(
    session: aiohttp.ClientSession,
    url: str,
    params: dict[str, str] | None = None,
) -> str:
    """
    Fetch the data from a URL as text.

    :param session: aiohttp session
    :param url: request URL
    :param params: request parameters, defaults to None
    :return: the data from a URL as text.
    """
    logger.debug(f"Fetching text from {url}...")
    if not params:
        params = {}
    async with session.get(url, params=params) as response:
        return await response.text()


def parse_latest_lodes_year(html: str, state: str, part: str, type_: str) -> int:
    """
    Parse the latest year of lodes data available for a specific state.

    Parses an Apache/Nginx-style directory listing and return the latest year
    from filenames that contain the given pattern matching the state, the part,
    the type type and end with ".csv.gz".

    Example:
        >>> html = '''
        >>> <table>
        >>>     <tr>
        >>>         <th valign="top"><img src="/icons/blank.gif" alt="[ICO]" /></th>
        >>>         <th><a href="?C=N;O=D">Name</a></th>
        >>>         <th><a href="?C=M;O=A">Last modified</a></th>
        >>>         <th><a href="?C=S;O=A">Size</a></th>
        >>>         <th><a href="?C=D;O=A">Description</a></th>
        >>>     </tr>
        >>>     <tr>
        >>>         <td valign="top"><img src="/icons/compressed.gif" alt="[ ]" /></td>
        >>>         <td>
        >>>             <a href="tx_od_aux_JT00_2002.csv.gz">
        >>>                 tx_od_aux_JT00_2002.csv.gz
        >>>             </a>
        >>>         </td>
        >>>         <td align="right">2023-04-03 12:30 </td>
        >>>         <td align="right">544K</td>
        >>>         <td>&nbsp;</td>
        >>>     </tr>
        >>>     <tr>
        >>>         <td valign="top"><img src="/icons/compressed.gif" alt="[ ]" /></td>
        >>>         <td>
        >>>             <a href="tx_od_aux_JT00_2003.csv.gz">
        >>>                 tx_od_aux_JT00_2003.csv.gz
        >>>             </a>
        >>>         </td>
        >>>         <td align="right">2023-04-03 12:30 </td>
        >>>         <td align="right">527K</td>
        >>>         <td>&nbsp;</td>
        >>>     </tr>
        >>> </table>
        >>> '''
        >>> parse_latest_lodes_year(html, "tx", "aux", "JT00")
        2003
    """
    soup = BeautifulSoup(html, "html.parser")
    parts = f"{state.lower()}_od_{part.lower()}_{type_}_"
    years = []

    for row in soup.find_all("tr"):
        link = row.find("a")
        if not link:
            continue

        name = link.text.strip()
        match = re.search(parts + r"(\d{4})\.csv\.gz$", name)
        if match:
            years.append(int(match.group(1)))

    if not years:
        raise ValueError(f"cannot identify the latest LODES year for `{parts}`")

    return max(years)


async def autodetect_latest_lodes_year(
    session: aiohttp.ClientSession,
    state_abbrev: str,
) -> int:
    """Return the latest year of LODES data available for a specific US state."""
    # Puerto Rico is part of the US but the US Census Bureau never collected
    # employment data. As a result we are just skipping it.
    part = "aux"
    type_ = "JT00"
    lehd_url = yarl.URL(LODES_URL) / state_abbrev.lower() / "od"
    logger.debug(f"Looking up latest LODES year for {state_abbrev} {part} {type_}")
    html_dir = await fetch_text(session=session, url=str(lehd_url))
    latest_year = parse_latest_lodes_year(html_dir, state_abbrev, part, type_)
    logger.debug(f"Found latest LODES year: {latest_year}")
    return latest_year
