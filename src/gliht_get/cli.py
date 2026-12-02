"""Command-line interface: ``gliht-get --help``."""

import argparse
import sys

from . import __version__
from ._http import human
from .core import download, find_sites, search
from .products import describe_products

CONFIRM_ABOVE_BYTES = 20 * 1024**3  # ask before downloading more than this (interactive only)

EXAMPLES = """
examples:
  gliht-get --list-products
  gliht-get --site Brookhaven_Jun2016 --dry-run
  gliht-get --geojson aoi.geojson --start 2016 --end 2020 --products las chm dtm
  gliht-get --site "AK_2022*" --products lidar_rasters --extract
  gliht-get --list-sites --start 2025-01-01
"""


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        prog="gliht-get",
        description="Search and download G-LiHT data from https://glihtdata.gsfc.nasa.gov/files/G-LiHT/",
        epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sel = ap.add_argument_group("what to download")
    sel.add_argument("--site", nargs="+", metavar="NAME",
                     help="site name(s); plain text matches any site containing it, or use * ? wildcards")
    sel.add_argument("--geojson", metavar="FILE", help="area of interest (lon/lat GeoJSON)")
    sel.add_argument("--bbox", nargs=4, type=float, metavar=("MINLON", "MINLAT", "MAXLON", "MAXLAT"),
                     help="area of interest as a lon/lat bounding box")
    sel.add_argument("--start", help="earliest acquisition date (YYYY, YYYY-MM or YYYY-MM-DD)")
    sel.add_argument("--end", help="latest acquisition date (YYYY, YYYY-MM or YYYY-MM-DD)")
    sel.add_argument("--products", nargs="+", default=["lidar"], metavar="P",
                     help="products or groups (default: lidar); see --list-products")

    out = ap.add_argument_group("output")
    out.add_argument("--out", default="gliht_data", help="output directory (default: gliht_data)")
    out.add_argument("--extract", action="store_true", help="unpack .gz / .tar.gz files after download")
    out.add_argument("--workers", type=int, default=4, help="parallel downloads (default: 4)")

    mode = ap.add_argument_group("modes")
    mode.add_argument("--dry-run", action="store_true", help="list matching files and sizes; download nothing")
    mode.add_argument("--list-sites", action="store_true", help="list matching sites and exit")
    mode.add_argument("--list-products", action="store_true", help="list product names and exit")
    mode.add_argument("-y", "--yes", action="store_true", help="don't ask before large downloads")
    mode.add_argument("--refresh-cache", action="store_true", help="ignore the cached site list, flight index and footprints and re-read them from the portal")
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.list_products:
        print(describe_products())
        return 0

    aoi = args.geojson
    if args.bbox:
        if aoi:
            sys.exit("Use either --geojson or --bbox, not both.")
        aoi = tuple(args.bbox)
    if not (args.site or aoi or args.start or args.end):
        sys.exit("Give at least one of --site, --geojson/--bbox, --start/--end "
                 "(otherwise this would select the entire archive).")

    try:
        sites = find_sites(args.site, aoi, args.start, args.end, refresh=args.refresh_cache)
    except (ValueError, OSError) as e:
        sys.exit(f"error: {e}")

    if args.list_sites:
        for s in sites:
            when = "unknown" if not s.start else (str(s.start) if s.start == s.end else f"{s.start:%Y-%m}")
            tiles = f"  ({len(s.tiles_in_aoi)}/{s.n_tiles} tiles in AOI)" if s.tiles_in_aoi else ""
            print(f"{s.name:<50} {when}{tiles}")
        print(f"\n{len(sites)} site(s)")
        return 0
    if not sites:
        print("No sites match those filters.")
        return 1

    try:
        items = search(args.products, sites=sites)
    except ValueError as e:
        sys.exit(f"error: {e}")
    if not items:
        return 1

    if args.dry_run:
        print("\nURLs:")
        print("\n".join(f"  {it.url}" for it in items))
        return 0

    total = sum(it.size for it in items)
    if total > CONFIRM_ABOVE_BYTES and not args.yes and sys.stdin.isatty():
        if input(f"Download ~{human(total)}? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Cancelled.")
            return 1

    results = download(items, args.out, extract_archives=args.extract, workers=args.workers)
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
