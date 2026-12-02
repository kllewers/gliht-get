"""gliht-get: search and download G-LiHT airborne LiDAR, hyperspectral and thermal data.

Quick start::

    import gliht_get as gg

    sites = gg.find_sites(aoi="my_area.geojson", start="2016", end="2020")
    items = gg.search(["las", "chm"], sites=sites)
    results = gg.download(items, out="gliht_data", extract_archives=True)
"""

__version__ = "0.2.0"

from ._http import BASE_URL, human
from .core import (
    CACHE_DIR,
    Item,
    Result,
    Site,
    download,
    extract,
    find_sites,
    flight_index,
    list_files,
    list_sites,
    search,
    site_dates,
    site_footprints,
    summarize,
    tiles_geojson,
    to_records,
)
from .geometry import load_aoi
from .products import GROUPS, PRODUCTS, describe_products, resolve_products

__all__ = [
    "BASE_URL", "CACHE_DIR", "GROUPS", "PRODUCTS", "Item", "Result", "Site",
    "describe_products", "download", "extract", "find_sites", "flight_index", "human", "list_files",
    "list_sites", "load_aoi", "resolve_products", "search", "site_dates",
    "site_footprints", "summarize", "tiles_geojson", "to_records",
]
