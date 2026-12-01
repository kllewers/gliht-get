"""G-LiHT product definitions: where each product lives inside a site folder."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Product:
    folder: str          # path inside the site folder
    pattern: str         # regex matched (case-insensitive) against the file name
    description: str
    recursive: bool = False
    tiled: bool = False  # one file per tile (c0r0 / l0s0) -> can be filtered by AOI


_RASTER = r"\.(tif|tar)(\.gz)?$"

PRODUCTS = {
    "las":         Product("lidar/las", r"\.la[sz](\.gz)?$", "LiDAR point cloud tiles", tiled=True),
    "chm":         Product("lidar/geotiff", r"_chm" + _RASTER, "Canopy height model"),
    "dtm":         Product("lidar/geotiff", r"_dtm" + _RASTER, "Digital terrain model"),
    "dsm":         Product("lidar/geotiff", r"_dsm" + _RASTER, "Digital surface model"),
    "slope":       Product("lidar/geotiff", r"_slope" + _RASTER, "Terrain slope"),
    "aspect":      Product("lidar/geotiff", r"_aspect" + _RASTER, "Terrain aspect"),
    "rugosity":    Product("lidar/geotiff", r"rugosity" + _RASTER, "Canopy/surface rugosity"),
    "mean":        Product("lidar/geotiff", r"_(chm|dsm)_mean" + _RASTER, "Mean CHM/DSM rasters"),
    "metrics":     Product("lidar/geotiff/metrics", r".", "LiDAR canopy metrics rasters", recursive=True),
    "lidar_refl":  Product("lidar/geotiff/lidar_refl", r".", "LiDAR intensity/reflectance rasters", recursive=True),
    "change_maps": Product("lidar/geotiff/change_maps", r".", "Change maps (some sites)", recursive=True),
    "lidar_kml":   Product("lidar/kml", r".", "KMZ previews and tile footprints", recursive=True),
    "lidar_shp":   Product("lidar/shp", r".", "Tile footprint shapefiles", recursive=True),
    "radiance":    Product("hyperspec", r"radiance", "Hyperspectral at-sensor radiance"),
    "reflectance": Product("hyperspec", r"refl", "Hyperspectral reflectance + VIs"),
    "hyperspec":   Product("hyperspec", r".", "Everything in hyperspec/", recursive=True),
    "thermal":     Product("thermal", r".", "Thermal data (some sites)", recursive=True),
    "metadata":    Product("metadata", r".", "Flight metadata PDF", recursive=True),
    "trajectory":  Product("trajectory", r".", "Aircraft trajectory (ascii/kml/shp)", recursive=True),
}

GROUPS = {
    "lidar": ["las", "chm", "dtm", "dsm", "slope", "aspect", "rugosity", "mean", "metrics", "lidar_refl"],
    "lidar_rasters": ["chm", "dtm", "dsm", "slope", "aspect", "rugosity", "mean"],
    "all": list(PRODUCTS),
}


def resolve_products(names):
    """Expand product names and groups into a de-duplicated list of product keys."""
    if isinstance(names, str):
        names = [names]
    out = []
    for n in names:
        for p in GROUPS.get(n.lower(), [n.lower()]):
            if p not in PRODUCTS:
                raise ValueError(f"Unknown product '{n}'. Options: {', '.join(list(PRODUCTS) + list(GROUPS))}")
            if p not in out:
                out.append(p)
    return out


def describe_products():
    """Return a printable table of products and groups."""
    lines = ["Products:"]
    lines += [f"  {k:<12} {p.description:<38} [{p.folder}/]" for k, p in PRODUCTS.items()]
    lines.append("\nGroups:")
    lines += [f"  {k:<12} {'every product above' if k == 'all' else ', '.join(v)}" for k, v in GROUPS.items()]
    return "\n".join(lines)
