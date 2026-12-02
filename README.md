# gliht-get

Search and download [G-LiHT](https://gliht.gsfc.nasa.gov/) (Goddard's LiDAR, Hyperspectral
& Thermal Imager) data from the GSFC data portal,
<https://glihtdata.gsfc.nasa.gov/files/G-LiHT/>, by:

- **site name**: `Brookhaven_Jun2016`, or patterns like `"AK_2022*"`
- **area of interest**: a GeoJSON file, GeoDataFrame or bounding box. LiDAR point cloud
  tiles are filtered tile by tile.
- **acquisition date**: `start="2016"`, `end="2020-06-30"`
- **product**: point clouds, CHM, DTM, DSM, canopy metrics, hyperspectral, ...

The downloader uses only the Python standard library. Downloads resume if interrupted,
skip files you already have, and write a manifest of what was saved.

![tutorial](https://img.shields.io/badge/tutorial-SCBI%20notebook-2e7d32) See
[`notebooks/scbi_tutorial.ipynb`](notebooks/scbi_tutorial.ipynb) for a full walkthrough at
the Smithsonian Conservation Biology Institute (SCBI) forest in Front Royal, Virginia.

## Install

### Option A: conda environment (recommended for the tutorial)

```bash
git clone https://github.com/kllewers/gliht-get.git
cd gliht-get
conda env create -f environment.yml     # creates the "gliht-get" env and installs this package
conda activate gliht-get
```

**On JupyterHub**, also register the environment as a kernel, then pick
**Python (gliht-get)** from the kernel menu (you may need to refresh the page):

```bash
python -m ipykernel install --user --name gliht-get --display-name "Python (gliht-get)"
```

### Option B: just the downloader

```bash
pip install git+https://github.com/kllewers/gliht-get.git
```

## Quick start (Python)

```python
import gliht_get as gg

# 1. Find flights over an area, within a date range
sites = gg.find_sites(aoi="data/scbi_forestgeo_plot.geojson", start="2020", end="2026")

# 2. List the files (nothing is downloaded yet); prints a size summary
items = gg.search(["las", "chm", "dtm"], sites=sites)

# 3. Download (and unpack .gz / .tar.gz)
results = gg.download(items, out="gliht_data", extract_archives=True)
```

Other helpers:

| function | what it does |
|---|---|
| `gg.describe_products()` | table of product names and groups |
| `gg.list_sites(site=..., start=..., end=...)` | filter portal sites by name/date (no AOI) |
| `gg.tiles_geojson(sites, aoi=...)` | tile outlines as GeoJSON, flagged `in_aoi`, ready for GeoPandas |
| `gg.list_files(site, products)` | files for one site |
| `gg.to_records(items)` | items as dicts, e.g. `pandas.DataFrame(gg.to_records(items))` |

`aoi` accepts a GeoJSON path or dict, a GeoDataFrame (any CRS, reprojected for you), or a
`(minlon, minlat, maxlon, maxlat)` tuple.

## Quick start (command line)

```bash
gliht-get --list-products
gliht-get --list-sites --start 2025-01-01
gliht-get --geojson data/scbi_forestgeo_plot.geojson --start 2020 --products las chm dtm --dry-run
gliht-get --site Brookhaven_Jun2016 --products lidar_rasters --extract --out gliht_data
```

`--dry-run` shows every file and the total size. The tool asks before downloading more
than 20 GB, and running the same command again resumes or skips finished files.

## Products

| name | contents | folder on portal |
|---|---|---|
| `las` | LiDAR point cloud tiles (`.las.gz`) | `lidar/las/` |
| `chm`, `dtm`, `dsm` | canopy height / terrain / surface models | `lidar/geotiff/` |
| `slope`, `aspect`, `rugosity`, `mean` | terrain and canopy structure rasters | `lidar/geotiff/` |
| `metrics` | gridded LiDAR canopy metrics | `lidar/geotiff/metrics/` |
| `lidar_refl` | LiDAR reflectance rasters | `lidar/geotiff/lidar_refl/` |
| `radiance`, `reflectance`, `hyperspec` | hyperspectral data (where flown) | `hyperspec/` |
| `thermal`, `metadata`, `trajectory`, `lidar_kml`, `lidar_shp`, `change_maps` | other files | |

Groups: `lidar` (point clouds + all LiDAR rasters), `lidar_rasters`, `all`.

## How the search works

Everything goes over HTTPS. Nothing uses FTP: the old `ftp://fusionftp.gsfc.nasa.gov`
server was retired in 2019, and the site at that address is now a web map that downloads
from the same portal.

- **Sites** are the folders under the portal root.
- **Flight index:** the [G-LiHT Data Center map](https://fusionftp.gsfc.nasa.gov/) is
  driven by one index file (`https://glihtdata.gsfc.nasa.gov/DATA/flightData.js`). It
  holds every published flight's date, outline and LiDAR tile corners. `gliht-get` uses
  it for dates and tile outlines.
- **Fallback:** a few portal folders aren't in the index. For those, dates are read from
  the folder name (`AK_20140712_x`, `Brookhaven_Jun2016`, `PR_8March2017`; a month-only
  name spans the whole month). Tile outlines come from the site's
  `lidar/kml/*_tiles.kmz`.
- **Area of interest:** tile outlines are intersected with your AOI, and only the
  overlapping LAS tiles are kept. Site-wide files (raster archives, hyperspectral swaths,
  metadata) are included whole for any site the AOI touches.
- **Caching:** the site list, flight index and fallback outlines are cached in
  `~/.cache/gliht_get` (set `GLIHT_CACHE` to move it) and refreshed daily. The first
  search of the day waits about 30 s while the portal builds its folder list. After that,
  searches take under a second. Use `--refresh-cache` (CLI) or `refresh=True` (Python)
  to re-read everything now.

## Tests

```bash
pytest
```

## Citing G-LiHT

Cook, B.D., et al. (2013). NASA Goddard's LiDAR, Hyperspectral and Thermal (G-LiHT)
Airborne Imager. *Remote Sensing*, 5(8), 4045–4066. https://doi.org/10.3390/rs5084045

`data/scbi_forestgeo_plot.geojson` is an **approximate** outline of the SCBI ForestGEO
plot for demonstration only.

## License

MIT. See [LICENSE](LICENSE).
