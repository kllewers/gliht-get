"""Pure-Python geometry: load an area of interest and test polygon intersections.

Rings are lists of (lon, lat) tuples. A one-point ring represents a point.
"""

import json
from pathlib import Path


def load_aoi(aoi):
    """Return a list of rings from an area of interest.

    ``aoi`` may be a path to a GeoJSON file, a GeoJSON dict, a (minlon, minlat, maxlon,
    maxlat) bounding box, or any object with ``__geo_interface__`` (e.g. a GeoDataFrame,
    which is reprojected to EPSG:4326 first). Holes are ignored, which can only add
    matches, never drop them.
    """
    if isinstance(aoi, (tuple, list)) and len(aoi) == 4 and all(isinstance(v, (int, float)) for v in aoi):
        rings = [bbox_ring(*aoi)]
    else:
        if isinstance(aoi, (str, Path)):
            with open(aoi) as f:
                gj = json.load(f)
        elif isinstance(aoi, dict):
            gj = aoi
        elif hasattr(aoi, "__geo_interface__"):
            if getattr(aoi, "crs", None) is not None and hasattr(aoi, "to_crs"):
                aoi = aoi.to_crs(4326)
            gj = aoi.__geo_interface__
        else:
            raise TypeError(f"Don't know how to read an AOI from {type(aoi).__name__}")
        rings = []
        _collect(gj, rings)

    if not rings:
        raise ValueError("The area of interest contains no geometries")
    for ring in rings:
        for x, y in ring:
            if not (-180 <= x <= 180 and -90 <= y <= 90):
                raise ValueError(f"AOI coordinates must be longitude/latitude (EPSG:4326); found ({x}, {y}). "
                                 "Reproject the GeoJSON and try again.")
    return rings


def _collect(gj, rings):
    t = gj["type"]
    if t == "FeatureCollection":
        for feat in gj["features"]:
            _collect(feat, rings)
    elif t == "Feature":
        if gj.get("geometry"):
            _collect(gj["geometry"], rings)
    elif t == "GeometryCollection":
        for g in gj["geometries"]:
            _collect(g, rings)
    elif t == "Polygon":
        rings.append([tuple(p[:2]) for p in gj["coordinates"][0]])
    elif t == "MultiPolygon":
        rings.extend([tuple(p[:2]) for p in poly[0]] for poly in gj["coordinates"])
    elif t == "Point":
        rings.append([tuple(gj["coordinates"][:2])])
    elif t == "MultiPoint":
        rings.extend([tuple(p[:2])] for p in gj["coordinates"])
    else:
        raise ValueError(f"Unsupported GeoJSON geometry type: {t} (use Polygon, MultiPolygon or Point)")


def bbox_ring(minx, miny, maxx, maxy):
    return [(minx, miny), (maxx, miny), (maxx, maxy), (minx, maxy), (minx, miny)]


def ring_bbox(r):
    xs, ys = [p[0] for p in r], [p[1] for p in r]
    return min(xs), min(ys), max(xs), max(ys)


def _point_in_ring(pt, ring):
    x, y = pt
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _orient(a, b, c):
    v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return (v > 0) - (v < 0)


def _on_seg(a, b, c):
    return min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])


def _segs_cross(p1, p2, q1, q2):
    o1, o2, o3, o4 = _orient(p1, p2, q1), _orient(p1, p2, q2), _orient(q1, q2, p1), _orient(q1, q2, p2)
    if o1 != o2 and o3 != o4:
        return True
    return ((o1 == 0 and _on_seg(p1, p2, q1)) or (o2 == 0 and _on_seg(p1, p2, q2)) or
            (o3 == 0 and _on_seg(q1, q2, p1)) or (o4 == 0 and _on_seg(q1, q2, p2)))


def rings_intersect(a, b):
    """True if two rings (polygons or points) overlap or touch."""
    ax0, ay0, ax1, ay1 = ring_bbox(a)
    bx0, by0, bx1, by1 = ring_bbox(b)
    if ax1 < bx0 or bx1 < ax0 or ay1 < by0 or by1 < ay0:
        return False
    if len(a) < 3:
        return _point_in_ring(a[0], b)
    if len(b) < 3:
        return _point_in_ring(b[0], a)
    if _point_in_ring(a[0], b) or _point_in_ring(b[0], a):
        return True
    ea, eb = list(zip(a, a[1:] + a[:1])), list(zip(b, b[1:] + b[:1]))
    return any(_segs_cross(p1, p2, q1, q2) for p1, p2 in ea for q1, q2 in eb)


def any_intersect(rings_a, rings_b):
    return any(rings_intersect(a, b) for a in rings_a for b in rings_b)
