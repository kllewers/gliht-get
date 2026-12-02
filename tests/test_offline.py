"""Tests that don't touch the network."""

import datetime as dt

import pytest

import gliht_get as gg
from gliht_get.core import _as_date, _match_name, _parse_tiles_kml, _tile_id
from gliht_get.geometry import bbox_ring, rings_intersect


@pytest.mark.parametrize("name, expected", [
    ("AK_20140712_DoD1", (dt.date(2014, 7, 12), dt.date(2014, 7, 12))),
    ("AK_20190713pm_FIA28", (dt.date(2019, 7, 13), dt.date(2019, 7, 13))),
    ("Brookhaven_Jun2016", (dt.date(2016, 6, 1), dt.date(2016, 6, 30))),
    ("AK_10Jul2014", (dt.date(2014, 7, 10), dt.date(2014, 7, 10))),
    ("PR_8March2017_FIA8_10", (dt.date(2017, 3, 8), dt.date(2017, 3, 8))),
    ("PR_2May018_FIA215", (dt.date(2018, 5, 2), dt.date(2018, 5, 2))),
    ("VA_20260824_pm_Front_Royal", (dt.date(2026, 8, 24), dt.date(2026, 8, 24))),
    ("Documents", None),
])
def test_site_dates(name, expected):
    assert gg.site_dates(name) == expected


def test_user_dates():
    assert _as_date("2016") == dt.date(2016, 1, 1)
    assert _as_date("2016", end=True) == dt.date(2016, 12, 31)
    assert _as_date("2016-02", end=True) == dt.date(2016, 2, 29)
    assert _as_date("2016-06-13") == dt.date(2016, 6, 13)


def test_match_name():
    assert _match_name("Brookhaven_Jun2016", ["brookhaven"])
    assert _match_name("AK_20220713_Kodiak5", ["AK_2022*"])
    assert not _match_name("AK_20210713_Kodiak5", ["AK_2022*"])


def test_tile_id():
    assert _tile_id("Brookhaven_Jun2016", "Brookhaven_Jun2016_c0r1.las.gz") == "c0r1"
    assert _tile_id("VA_20260824_pm_Front_Royal", "VA_20260824_pm_Front_Royal_l0s3.las.gz") == "l0s3"


def test_products():
    assert gg.resolve_products(["las", "chm", "las"]) == ["las", "chm"]
    assert "las" in gg.resolve_products("lidar")
    with pytest.raises(ValueError):
        gg.resolve_products("nope")


def test_intersections():
    a = bbox_ring(0, 0, 2, 2)
    assert rings_intersect(a, bbox_ring(1, 1, 3, 3))          # overlap
    assert rings_intersect(a, bbox_ring(0.5, 0.5, 1, 1))      # contained
    assert rings_intersect(a, bbox_ring(2, 0, 3, 1))          # touching edge
    assert not rings_intersect(a, bbox_ring(3, 3, 4, 4))      # disjoint
    assert rings_intersect(a, [(1, 1)])                       # point inside
    # bounding boxes overlap but a thin diagonal triangle does not
    assert not rings_intersect([(0, 0), (1, 0), (0, 1), (0, 0)], bbox_ring(0.8, 0.8, 1, 1))


def test_load_aoi(tmp_path):
    assert len(gg.load_aoi((-78.2, 38.8, -78.1, 38.9))) == 1
    gj = {"type": "Feature", "properties": {}, "geometry": {"type": "MultiPolygon", "coordinates": [
        [[[0, 0], [1, 0], [1, 1], [0, 0]]], [[[5, 5], [6, 5], [6, 6], [5, 5]]]]}}
    assert len(gg.load_aoi(gj)) == 2
    with pytest.raises(ValueError):
        gg.load_aoi({"type": "Point", "coordinates": [500000, 4300000]})  # projected, not lon/lat


KML = b"""<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>
<Placemark ID="0"><name>c0r0</name><MultiGeometry><Point><coordinates>1,1,0</coordinates></Point>
<Polygon><outerBoundaryIs><LinearRing><coordinates>0,0,0 2,0,0 2,2,0 0,2,0 0,0,0</coordinates>
</LinearRing></outerBoundaryIs></Polygon></MultiGeometry></Placemark></Document></kml>"""


def test_index_parsing():
    from gliht_get.core import _index_dates, _index_tiles, _parse_index
    text = 'var flightData = {"X_Jun2016": {"date": "June 2016", "bounds": [[0, 0], [1, 1]], "cells": ' \
           '{"c0r0": {"bounds": [10.0, -70.0, 10.0, -69.0, 11.0, -69.0, 11.0, -70.0]}}}};\n'
    idx = _parse_index(text)
    assert _index_dates(idx["X_Jun2016"]["date"]) == (dt.date(2016, 6, 1), dt.date(2016, 6, 30))
    assert _index_dates("August 24 2026") == (dt.date(2026, 8, 24), dt.date(2026, 8, 24))
    assert _index_dates("sometime") is None
    ring = _index_tiles(idx["X_Jun2016"])["c0r0"][0]
    assert ring[0] == (-70.0, 10.0) and ring[0] == ring[-1] and len(ring) == 5  # (lon, lat), closed


def test_parse_tiles_kml():
    tiles = _parse_tiles_kml(KML)
    assert list(tiles) == ["c0r0"]
    assert tiles["c0r0"][0][2] == (2.0, 2.0)
