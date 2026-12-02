"""Small HTTP helpers for the G-LiHT data portal (Apache directory listings)."""

import functools
import http.client
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

BASE_URL = "https://glihtdata.gsfc.nasa.gov/files/G-LiHT/"
USER_AGENT = "gliht-get (python-urllib)"
RETRIES = 5

NET_ERRORS = (urllib.error.URLError, http.client.HTTPException, OSError)


def site_url(site, sub=""):
    """URL of a folder inside a site, e.g. site_url("Brookhaven_Jun2016", "lidar/las")."""
    path = urllib.parse.quote(site.strip("/")) + "/"
    if sub:
        path += urllib.parse.quote(sub.strip("/")) + "/"
    return BASE_URL + path


def retry_notice(url, err, wait):
    """Tell the user a request is being retried, so a slow server doesn't look like a hang."""
    print(f"  network problem ({err}) for {url.rsplit('/', 1)[-1] or url}; retrying in {wait}s ...",
          file=sys.stderr, flush=True)


def request(url, headers=None, method="GET", timeout=60, retries=RETRIES):
    """Open a URL, retrying transient failures (5xx, timeouts) with exponential backoff.

    ``timeout`` applies to connecting and to each read, so a stalled server fails after
    ``timeout`` seconds rather than hanging.
    """
    hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=hdrs, method=method)
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == retries:
                raise
            err = e
        except NET_ERRORS as e:
            if attempt == retries:
                raise
            err = e
        wait = min(2 ** attempt, 30)
        retry_notice(url, err, wait)
        time.sleep(wait)


def fetch_bytes(url):
    with request(url) as r:
        return r.read()


_ROW = re.compile(
    r'<a href="([^"?/][^"]*)">.*?</a>\s*</td>\s*<td[^>]*>([^<]*)</td>\s*<td[^>]*>([^<]*)</td>', re.S
)
_UNITS = {"K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}


def parse_size(s):
    m = re.fullmatch(r"([\d.]+)([KMGT]?)", s.strip())
    return int(float(m.group(1)) * _UNITS.get(m.group(2), 1)) if m else 0


@dataclass(frozen=True)
class Entry:
    name: str
    url: str
    is_dir: bool
    size: int  # approximate, from the directory listing


@functools.lru_cache(maxsize=None)
def list_dir(url):
    """Parse an Apache directory listing. Returns () if the folder does not exist."""
    if not url.endswith("/"):
        url += "/"
    try:
        html = fetch_bytes(url).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return ()
        raise
    entries = []
    for href, _modified, size in _ROW.findall(html):
        name = urllib.parse.unquote(href.rstrip("/"))
        entries.append(Entry(name, urllib.parse.urljoin(url, href), href.endswith("/"), parse_size(size)))
    return tuple(entries)


def walk(url, recursive, prefix=""):
    """Yield (relative_path, Entry) for every file under url."""
    for e in list_dir(url):
        rel = f"{prefix}{e.name}"
        if e.is_dir:
            if recursive:
                yield from walk(e.url, True, rel + "/")
        else:
            yield rel, e


def human(n):
    """Format a byte count, e.g. 1536 -> '1.5 KB'."""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
