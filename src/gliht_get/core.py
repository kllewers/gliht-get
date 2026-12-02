"""Find, list and download G-LiHT data from https://glihtdata.gsfc.nasa.gov/files/G-LiHT/."""

import calendar
import concurrent.futures as cf
import csv
import datetime as dt
import fnmatch
import gzip
import io
import json
import os
import re
import shutil
import tarfile
import threading
import time
import urllib.error
import warnings
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import _http
from ._http import NET_ERRORS, RETRIES, human, list_dir, site_url, walk
from .geometry import any_intersect, bbox_ring, load_aoi
from .products import PRODUCTS, resolve_products

CACHE_DIR = Path(os.environ.get("GLIHT_CACHE", Path.home() / ".cache" / "gliht_get"))
CHUNK = 1024 * 1024

# Index behind the G-LiHT Data Center web map (https://fusionftp.gsfc.nasa.gov/): every
# published flight with its date, outline and tile corners. Regenerated on the server daily.
INDEX_URL = "https://glihtdata.gsfc.nasa.gov/DATA/flightData.js"
INDEX_MAX_AGE = 24 * 3600  # seconds before checking the server for a newer index


# --------------------------------------------------------------------------------------
# Sites and dates
# --------------------------------------------------------------------------------------
@dataclass
class Site:
    """A G-LiHT acquisition (one folder on the portal)."""

    name: str
    start: "dt.date | None"  # first/last day of acquisition, parsed from the name
    end: "dt.date | None"
    tiles_in_aoi: "tuple | None" = None  # tile ids overlapping the AOI (None if no AOI was given)
    n_tiles: "int | None" = None         # total tiles at the site (None if not checked)

    @property
    def url(self):
        return site_url(self.name)


_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
_YMD = re.compile(r"(?<!\d)((?:19|20)\d{2})(\d{2})(\d{2})(?!\d)")
_DMY = re.compile(r"(?<![A-Za-z])(\d{1,2})?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[_-]?"
                  r"(\d{4}|\d{2,3})(?!\d)", re.I)


def site_dates(name):
    """(first_day, last_day) of the acquisition implied by a site name, or None.

    Handles names like ``AK_20140712_x``, ``Brookhaven_Jun2016`` and ``PR_8March2017``.
    A month-only name (``Jun2016``) spans the whole month.
    """
    m = _YMD.search(name)
    if m:
        try:
            d = dt.date(int(m[1]), int(m[2]), int(m[3]))
            return d, d
        except ValueError:
            pass
    m = _DMY.search(name)
    if m:
        year = int(m[3])
        year = year if year >= 1000 else 2000 + year % 100
        month = _MONTHS[m[2].lower()]
        try:
            if m[1]:
                d = dt.date(year, month, int(m[1]))
                return d, d
            return dt.date(year, month, 1), dt.date(year, month, calendar.monthrange(year, month)[1])
        except ValueError:
            return None
    return None


def _as_date(value, end=False):
    """Accept a date, datetime, or 'YYYY' / 'YYYY-MM' / 'YYYY-MM-DD' string."""
    if value is None or isinstance(value, dt.date) and not isinstance(value, dt.datetime):
        return value
    if isinstance(value, dt.datetime):
        return value.date()
    parts = [int(p) for p in str(value).split("-")]
    if len(parts) == 1:
        return dt.date(parts[0], 12, 31) if end else dt.date(parts[0], 1, 1)
    if len(parts) == 2:
        y, m = parts
        return dt.date(y, m, calendar.monthrange(y, m)[1] if end else 1)
    return dt.date(*parts)


# --------------------------------------------------------------------------------------
# Flight index (fast path for dates and tile outlines)
# --------------------------------------------------------------------------------------
_index_lock = threading.Lock()
_index = None


def _parse_index(text):
    start, end = text.index("{"), len(text.rstrip().rstrip(";"))
    return json.loads(text[start:end])


def flight_index(refresh=False):
    """The G-LiHT web map's flight index as {site: entry}, or {} if it can't be fetched.

    Cached in CACHE_DIR/flightData.js. After INDEX_MAX_AGE the server is asked whether it
    has changed (a cheap request), so the 23 MB file is only re-downloaded when updated.
    A stale copy is used if the server is unreachable.
    """
    global _index
    with _index_lock:
        if _index is not None and not refresh:
            return _index
        path = CACHE_DIR / "flightData.js"
        etag_path = CACHE_DIR / "flightData.etag"
        fresh = path.exists() and time.time() - path.stat().st_mtime < INDEX_MAX_AGE
        if refresh or not fresh:
            hdrs = {}
            if path.exists() and etag_path.exists() and not refresh:
                hdrs["If-None-Match"] = etag_path.read_text().strip()
            try:
                with _http.request(INDEX_URL, headers=hdrs, timeout=120) as r:
                    data, etag = r.read(), r.headers.get("ETag")
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(path.name + ".part")
                tmp.write_bytes(data)
                os.replace(tmp, path)
                if etag:
                    etag_path.write_text(etag)
            except urllib.error.HTTPError as e:
                if e.code == 304:  # not modified
                    path.touch()
                elif not path.exists():
                    warnings.warn(f"Flight index unavailable ({e}); falling back to per-site footprint files.")
            except NET_ERRORS as e:
                if not path.exists():
                    warnings.warn(f"Flight index unavailable ({e}); falling back to per-site footprint files.")
        try:
            _index = _parse_index(path.read_text()) if path.exists() else {}
        except ValueError:
            warnings.warn("Flight index could not be parsed; falling back to per-site footprint files.")
            _index = {}
        return _index


def _index_dates(text):
    """Parse the index's 'August 24 2026' or 'June 2016' into (first_day, last_day)."""
    text = " ".join(str(text).split())
    for fmt in ("%B %d %Y", "%b %d %Y"):
        try:
            d = dt.datetime.strptime(text, fmt).date()
            return d, d
        except ValueError:
            pass
    for fmt in ("%B %Y", "%b %Y"):
        try:
            d = dt.datetime.strptime(text, fmt).date()
            return d, d.replace(day=calendar.monthrange(d.year, d.month)[1])
        except ValueError:
            pass
    return None


def _index_tiles(entry):
    """{tile_id: [ring]} from an index entry. Corners are stored as lat, lon, lat, lon, ..."""
    tiles = {}
    for tile, cell in entry.get("cells", {}).items():
        b = cell.get("bounds") or []
        ring = [(b[i + 1], b[i]) for i in range(0, len(b) - 1, 2)]
        if len(ring) >= 3:
            tiles[tile] = [ring + ring[:1]]
    return tiles


def _match_name(name, patterns):
    low = name.lower()
    for p in patterns:
        p = p.lower().strip("/")
        if any(ch in p for ch in "*?["):
            if fnmatch.fnmatchcase(low, p):
                return True
        elif p in low:
            return True
    return False


def _site_names(refresh=False):
    """Folder names at the portal root. The server takes ~30 s to build this page, so the
    list is cached for INDEX_MAX_AGE (pass refresh=True to re-read it now)."""
    cache = CACHE_DIR / "sites.json"
    if not refresh and cache.exists() and time.time() - cache.stat().st_mtime < INDEX_MAX_AGE:
        try:
            return json.loads(cache.read_text())
        except ValueError:
            pass
    try:
        names = [e.name for e in list_dir(_http.BASE_URL) if e.is_dir]
    except NET_ERRORS:
        if cache.exists():  # server unreachable: use the stale list
            return json.loads(cache.read_text())
        raise
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(names))
    return names


def list_sites(site=None, start=None, end=None, refresh=False):
    """List portal sites, optionally filtered by name and acquisition date.

    site:  a name or list of names. Plain text matches any site containing it
           ("Brookhaven"); ``*`` and ``?`` work as wildcards ("AK_2022*").
    start, end: date or "YYYY" / "YYYY-MM" / "YYYY-MM-DD". Dates come from the flight
           index, or are read from the folder name for sites not in it. Sites with no
           known date are dropped when a date filter is given.
    refresh: re-read the site list and flight index now instead of using today's cache.
    """
    names = _site_names(refresh)
    if site:
        names = [n for n in names if _match_name(n, [site] if isinstance(site, str) else site)]
    index = flight_index(refresh)

    def dates(n):
        d = _index_dates(index[n].get("date", "")) if n in index else None
        return d or site_dates(n) or (None, None)

    sites = [Site(n, *dates(n)) for n in names]
    lo, hi = _as_date(start), _as_date(end, end=True)
    if lo or hi:
        lo, hi = lo or dt.date.min, hi or dt.date.max
        sites = [s for s in sites if s.start and s.end >= lo and s.start <= hi]
    return sorted(sites, key=lambda s: (s.start or dt.date.min, s.name))


# --------------------------------------------------------------------------------------
# Tile footprints (<site>/lidar/kml[/tiles]/<site>_tiles.kmz)
# --------------------------------------------------------------------------------------
def _parse_tiles_kml(data):
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            data = z.read(next(n for n in z.namelist() if n.lower().endswith(".kml")))
    root = ET.fromstring(data)
    tiles = {}
    for pm in root.iterfind(".//{*}Placemark"):
        name = (pm.findtext("{*}name") or "").strip()
        for coords in pm.iterfind(".//{*}outerBoundaryIs//{*}coordinates"):
            ring = [tuple(float(v) for v in tok.split(",")[:2]) for tok in coords.text.split()]
            if name and len(ring) >= 3:
                tiles.setdefault(name, []).append(ring)
    return tiles


def site_footprints(site, refresh=False):
    """Tile outlines for a site as {tile_id: [ring, ...]}; {} if the site has none.

    Uses the flight index when the site is in it; otherwise reads the site's
    ``*_tiles.kmz`` (cached in ~/.cache/gliht_get; set $GLIHT_CACHE to change).
    """
    name = site.name if isinstance(site, Site) else site
    index = flight_index()
    if name in index:
        tiles = _index_tiles(index[name])
        if tiles:
            return tiles
    cache = CACHE_DIR / "footprints" / f"{name}.json"
    if cache.exists() and not refresh:
        return {k: [[tuple(p) for p in r] for r in v] for k, v in json.loads(cache.read_text()).items()}
    tiles = {}
    for sub in ("lidar/kml", "lidar/kml/tiles"):
        kmz = [e for e in list_dir(site_url(name, sub))
               if not e.is_dir and re.search(r"_tiles\.km[lz]$", e.name, re.I)]
        if kmz:
            tiles = _parse_tiles_kml(_http.fetch_bytes(kmz[0].url))
            break
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(tiles))
    return tiles


def find_sites(site=None, aoi=None, start=None, end=None, refresh=False, verbose=True):
    """Find sites by name, date and/or area of interest.

    aoi: GeoJSON path or dict, (minlon, minlat, maxlon, maxlat) tuple, or a GeoDataFrame.
         Only sites with at least one LiDAR tile overlapping it are returned, and
         ``Site.tiles_in_aoi`` lists those tiles.
    """
    sites = list_sites(site, start, end, refresh=refresh)
    if aoi is None:
        return sites
    rings = load_aoi(aoi)

    # Flights in the index whose overall outline misses the AOI can be skipped outright.
    index = flight_index()

    def may_overlap(s):
        b = index.get(s.name, {}).get("bounds")
        if not b:
            return True
        (lat0, lon0), (lat1, lon1) = b
        return any_intersect([bbox_ring(min(lon0, lon1), min(lat0, lat1), max(lon0, lon1), max(lat0, lat1))], rings)

    sites = [s for s in sites if may_overlap(s)]
    n_slow = sum(s.name not in index and (refresh or not (CACHE_DIR / "footprints" / f"{s.name}.json").exists())
                 for s in sites)
    if verbose and n_slow:
        print(f"Checking tile footprint files for {n_slow} site(s) not in the flight index "
              f"(cached in {CACHE_DIR}) ...")
    hits, no_fp = [], 0
    with cf.ThreadPoolExecutor(16) as ex:
        futs = {ex.submit(site_footprints, s.name, refresh): s for s in sites}
        for fut in cf.as_completed(futs):
            s = futs[fut]
            try:
                tiles = fut.result()
            except Exception as e:  # noqa: BLE001 - one unreadable site shouldn't stop the search
                if verbose:
                    print(f"  warning: could not read footprints for {s.name}: {e}")
                continue
            if not tiles:
                no_fp += 1
                continue
            hit = tuple(sorted(t for t, r in tiles.items() if any_intersect(r, rings)))
            if hit:
                s.tiles_in_aoi, s.n_tiles = hit, len(tiles)
                hits.append(s)
    if verbose and no_fp:
        print(f"Note: {no_fp} site(s) have no tile footprint file, so they can't be matched to an AOI.")
    return sorted(hits, key=lambda s: (s.start or dt.date.min, s.name))


def tiles_geojson(sites, aoi=None):
    """GeoJSON FeatureCollection of tile outlines (properties: site, tile, in_aoi).

    Handy for mapping: ``geopandas.GeoDataFrame.from_features(tiles_geojson(sites), crs=4326)``.
    """
    rings = load_aoi(aoi) if aoi is not None else None
    feats = []
    for s in sites if isinstance(sites, (list, tuple)) else [sites]:
        name = s.name if isinstance(s, Site) else s
        for tile, polys in site_footprints(name).items():
            props = {"site": name, "tile": tile}
            if rings is not None:
                props["in_aoi"] = any_intersect(polys, rings)
            coords = [[[list(p) for p in r]] for r in polys]
            geom = {"type": "Polygon", "coordinates": coords[0]} if len(coords) == 1 else \
                   {"type": "MultiPolygon", "coordinates": coords}
            feats.append({"type": "Feature", "properties": props, "geometry": geom})
    return {"type": "FeatureCollection", "features": feats}


# --------------------------------------------------------------------------------------
# Searching for files
# --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Item:
    """One downloadable file."""

    site: str
    product: str
    path: str  # path inside the site folder, e.g. "lidar/las/<site>_c0r0.las.gz"
    url: str
    size: int  # approximate bytes, from the directory listing
    tile: "str | None" = None

    @property
    def filename(self):
        return self.path.rsplit("/", 1)[-1]


def _tile_id(site, filename):
    stem = filename[len(site) + 1:] if filename.startswith(site + "_") else filename
    return stem.split(".")[0]


def list_files(site, products="lidar", tiles=None):
    """List the files of `products` for one site.

    tiles: if given, tiled products (LAS point clouds) are limited to these tile ids.
    """
    name = site.name if isinstance(site, Site) else site
    if tiles is None and isinstance(site, Site):
        tiles = site.tiles_in_aoi
    keep = set(tiles) if tiles is not None else None
    items, seen = [], set()
    for pname in resolve_products(products):
        prod = PRODUCTS[pname]
        rx = re.compile(prod.pattern, re.I)
        for rel, e in walk(site_url(name, prod.folder), prod.recursive):
            if not rx.search(e.name) or e.url in seen:
                continue
            tid = _tile_id(name, e.name) if prod.tiled else None
            if keep is not None and tid is not None and tid not in keep:
                continue
            seen.add(e.url)
            items.append(Item(name, pname, f"{prod.folder}/{rel}", e.url, e.size, tid))
    return items


def search(products="lidar", sites=None, site=None, aoi=None, start=None, end=None, verbose=True):
    """Find files to download.

    Either pass ``sites`` (from :func:`find_sites`) or the same filters find_sites takes
    (``site``, ``aoi``, ``start``, ``end``). With an AOI, LAS tiles are limited to those
    overlapping it; site-wide files (rasters, hyperspectral, metadata) are included whole.
    """
    if sites is None:
        if not (site or aoi is not None or start or end):
            raise ValueError("Give sites=..., or at least one of site/aoi/start/end "
                             "(otherwise this would select the whole archive).")
        sites = find_sites(site, aoi, start, end, verbose=verbose)
    elif isinstance(sites, (str, Site)):
        sites = [sites]
    with cf.ThreadPoolExecutor(8) as ex:
        items = [i for res in ex.map(lambda s: list_files(s, products), sites) for i in res]
    if verbose:
        print(summarize(items))
    return items


def summarize(items):
    """Printable per-site/per-product summary of a list of Items."""
    if not items:
        return "No files found."
    groups = {}
    for it in items:
        n, b = groups.get((it.site, it.product), (0, 0))
        groups[(it.site, it.product)] = (n + 1, b + it.size)
    lines = [f"  {s:<40} {p:<12} {n:>4} file(s)  ~{human(b)}" for (s, p), (n, b) in sorted(groups.items())]
    lines.append(f"Total: {len(items)} file(s), ~{human(sum(i.size for i in items))}")
    return "\n".join(lines)


def to_records(items):
    """Items as a list of dicts (e.g. for ``pandas.DataFrame(to_records(items))``)."""
    return [asdict(i) for i in items]


# --------------------------------------------------------------------------------------
# Downloading
# --------------------------------------------------------------------------------------
@dataclass
class Result:
    item: Item
    path: Path         # downloaded file
    status: str        # "done", "exists" or "failed: <reason>"
    bytes: int = 0
    extracted: list = field(default_factory=list)  # files produced by extraction

    @property
    def ok(self):
        return not self.status.startswith("failed")


def _download_one(item, out_dir):
    dest = Path(out_dir) / item.site / item.path
    dest.parent.mkdir(parents=True, exist_ok=True)
    with _http.request(item.url, method="HEAD") as r:
        total = int(r.headers.get("Content-Length") or 0)
    if dest.exists() and (not total or dest.stat().st_size == total):
        return dest, "exists", dest.stat().st_size

    part = dest.with_name(dest.name + ".part")
    for attempt in range(RETRIES + 1):
        have = part.stat().st_size if part.exists() else 0
        if total and have >= total:
            if have > total:
                part.unlink()
                continue
            break
        try:
            hdrs = {"Range": f"bytes={have}-"} if have else {}
            # retries=0: this loop does the retrying (and resumes from the bytes we have)
            with _http.request(item.url, headers=hdrs, timeout=60, retries=0) as r:
                with open(part, "ab" if have and r.status == 206 else "wb") as f:
                    shutil.copyfileobj(r, f, CHUNK)
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == RETRIES:
                raise
            wait = min(2 ** attempt, 30)
            _http.retry_notice(item.url, e, wait)
            time.sleep(wait)
            continue
        except NET_ERRORS as e:
            if attempt == RETRIES:
                raise
            wait = min(2 ** attempt, 30)
            _http.retry_notice(item.url, e, wait)
            time.sleep(wait)
            continue
        if not total:
            break
    size = part.stat().st_size
    if total and size != total:
        raise IOError(f"incomplete download ({size} of {total} bytes)")
    os.replace(part, dest)
    return dest, "done", size


def extract(path):
    """Unpack .tar.gz/.tgz/.tar or decompress .gz next to the archive (archive is kept).

    Returns the list of extracted files. Safe to call again (already-extracted files are reused).
    """
    path = Path(path)
    name = path.name.lower()
    if name.endswith((".tar.gz", ".tgz", ".tar")):
        with tarfile.open(path) as tf:
            members = [m for m in tf.getmembers() if m.isfile()]
            outs = [path.parent / m.name for m in members]
            if not all(o.exists() for o in outs):
                kw = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
                tf.extractall(path.parent, members=members, **kw)
        return outs
    if name.endswith(".gz"):
        out = path.with_suffix("")
        if not out.exists():
            tmp = out.with_name(out.name + ".part")
            with gzip.open(path, "rb") as src, open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst, CHUNK)
            os.replace(tmp, out)
        return [out]
    return []


def download(items, out="gliht_data", extract_archives=False, workers=4, verbose=True):
    """Download Items to ``out/<site>/<path on the portal>``.

    Interrupted downloads resume, finished files are skipped, and transient errors are
    retried. With ``extract_archives=True`` .gz/.tar.gz files are unpacked after download.
    Writes ``out/download_manifest.csv`` and returns a list of :class:`Result`.
    """
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    lock, results = threading.Lock(), []

    def job(it):
        res = Result(it, out / it.site / it.path, "")
        try:
            res.path, res.status, res.bytes = _download_one(it, out)
            if extract_archives:
                res.extracted = extract(res.path)
        except Exception as e:  # noqa: BLE001 - report and carry on with other files
            res.status = f"failed: {e}"
        with lock:
            results.append(res)
            if verbose:
                print(f"[{len(results)}/{len(items)}] {res.status:<7} {it.site}/{it.path} ({human(res.bytes)})",
                      flush=True)
        return res

    with cf.ThreadPoolExecutor(max(1, workers)) as ex:
        list(ex.map(job, items))

    with open(out / "download_manifest.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["site", "product", "url", "local_path", "bytes", "status"])
        for r in sorted(results, key=lambda r: r.item.url):
            w.writerow([r.item.site, r.item.product, r.item.url, r.path, r.bytes, r.status])

    if verbose:
        bad = sum(not r.ok for r in results)
        print(f"Finished: {len(results) - bad} ok, {bad} failed. Manifest: {out / 'download_manifest.csv'}")
        if bad:
            print("Run the same download again to retry failed files (finished files are skipped).")
    return sorted(results, key=lambda r: r.item.url)
