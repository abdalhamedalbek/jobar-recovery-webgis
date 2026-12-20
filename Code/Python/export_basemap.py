from __future__ import print_function

import json
import os
import sqlite3
import struct
import sys
from collections import defaultdict

import arcpy


LAND = {
    "residential": "urban", "industrial": "urban", "retail": "urban", "commercial": "urban",
    "farmland": "crops", "orchard": "crops", "farmyard": "crops", "allotments": "crops",
    "park": "green", "forest": "green", "meadow": "green", "grass": "green",
    "cemetery": "green", "recreation_ground": "green", "scrub": "green",
}
ROADS = {
    "motorway": "highway", "trunk": "highway", "primary": "highway",
    "secondary": "collector", "tertiary": "collector",
    "residential": "street", "unclassified": "street", "living_street": "street",
    "service": "lane", "pedestrian": "lane", "track": "lane", "footway": "lane",
}
ROADS.update({name + "_link": ROADS[name] for name in ("motorway", "trunk", "primary", "secondary", "tertiary")})


def envelope_size(blob):
    return (0, 32, 48, 48, 64)[(ord(blob[3]) >> 1) & 7]


def intersects(blob, extent):
    if not blob or ord(blob[3]) & 16:
        return False
    byte_order = "<" if ord(blob[3]) & 1 else ">"
    if envelope_size(blob):
        west, east, south, north = struct.unpack_from(byte_order + "4d", blob, 8)
    else:
        wkb_order = "<" if ord(blob[8]) else ">"
        west, south = struct.unpack_from(wkb_order + "2d", blob, 13)
        east, north = west, south
    return west <= extent.XMax and east >= extent.XMin and south <= extent.YMax and north >= extent.YMin


def export(gdb, geopackage, output):
    source_sr, target_sr = arcpy.SpatialReference(4326), arcpy.SpatialReference(32637)
    mask = os.path.join(gdb, "Study_Area_Mask_UTM37N")
    with arcpy.da.SearchCursor(mask, ["SHAPE@"]) as rows:
        extent = next(rows)[0].extent
        west, south, east, north = extent.XMin, extent.YMin, extent.XMax, extent.YMax
        for geometry, in rows:
            extent = geometry.extent
            west, south = min(west, extent.XMin), min(south, extent.YMin)
            east, north = max(east, extent.XMax), max(north, extent.YMax)

    def clip_extent(horizontal, vertical):
        return arcpy.Extent(west - horizontal, south - vertical, east + horizontal, north + vertical)

    context = clip_extent(7800, 3900)
    buildings_extent = clip_extent(1300, 1300)
    db = sqlite3.connect(geopackage)
    db.execute("PRAGMA query_only = ON")
    polygons, lines, buildings, labels = defaultdict(list), defaultdict(list), defaultdict(list), []

    def local(x, y):
        return [int(round(x - west)), int(round(north - y))]

    def features(table, groups, clip, extra_fields=""):
        srs = db.execute("SELECT srs_id FROM gpkg_geometry_columns WHERE table_name=?", (table,)).fetchone()
        if not srs or srs[0] not in (4326, 100000):
            raise ValueError("Expected longitude and latitude in " + table)
        corners = [arcpy.Point(clip.XMin, clip.YMin), arcpy.Point(clip.XMin, clip.YMax),
                   arcpy.Point(clip.XMax, clip.YMin), arcpy.Point(clip.XMax, clip.YMax)]
        geographic = arcpy.Multipoint(arcpy.Array(corners), target_sr).projectAs(source_sr).extent
        db.create_function("in_context", 1, lambda blob: intersects(blob, geographic))
        where = "in_context(geom)"
        params = tuple(sorted(groups)) if groups else ()
        if params:
            where = "fclass IN (" + ",".join("?" for _ in params) + ") AND " + where
        cursor = db.execute("SELECT fclass, geom" + extra_fields + " FROM " + table + " WHERE " + where, params)
        for row in cursor:
            category, blob = row[:2]
            offset = 8 + envelope_size(blob)
            geometry = arcpy.FromWKB(bytearray(blob[offset:]), source_sr).projectAs(target_sr)
            bounds = geometry.extent
            if geometry.type != "point" and (bounds.XMin < clip.XMin or bounds.YMin < clip.YMin
                    or bounds.XMax > clip.XMax or bounds.YMax > clip.YMax):
                geometry = geometry.clip(clip)
            if geometry.pointCount:
                yield groups.get(category, category), geometry, row[2:]

    def paths(geometry, key):
        return [[local(x, y) for x, y in ring] for ring in json.loads(geometry.JSON)[key]]

    for category, geometry, _ in features("gis_osm_landuse_a_free", LAND, context):
        polygons[category].extend(paths(geometry, "rings"))
    for _, geometry, _ in features("gis_osm_water_a_free", {}, context):
        polygons["water"].extend(paths(geometry, "rings"))
    for category, geometry, _ in features("gis_osm_roads_free", ROADS, context):
        lines[category].extend(paths(geometry, "paths"))
    for _, geometry, _ in features("gis_osm_waterways_free", {"river": "water", "canal": "water", "stream": "water"}, context):
        lines["water"].extend(paths(geometry, "paths"))
    for _, geometry, _ in features("gis_osm_buildings_a_free", {}, buildings_extent):
        footprint = paths(geometry, "rings")
        x, y = footprint[0][0]
        buildings[(x // 650, y // 650)].extend(footprint)
    for _, geometry, _ in features("gis_osm_places_free", {"national_capital": "capital"}, context):
        point = geometry.firstPoint
        labels.append({"name": "Damascus", "point": local(point.X, point.Y)})

    db.close()
    tiles = []
    for _, rings in sorted(buildings.items()):
        vertices = [point for ring in rings for point in ring]
        xs, ys = zip(*vertices)
        tiles.append({"box": [min(xs), min(ys), max(xs), max(ys)], "rings": rings})
    if not (polygons["urban"] and lines["highway"] and lines["street"] and tiles and labels):
        raise ValueError("The basemap is missing expected map features")
    context_bounds = local(context.XMin, context.YMax) + local(context.XMax, context.YMin)
    payload = {"polygons": polygons, "lines": lines, "buildings": tiles,
               "labels": labels, "bounds": context_bounds}
    with open(output, "wb") as destination:
        destination.write("window.JOBAR_BASEMAP = ")
        destination.write(json.dumps(payload, separators=(",", ":"), sort_keys=True))
        destination.write(";\n")
    print("Exported %d road sections, %d land and water rings, %d building rings and %d place labels" % (
        sum(len(group) for key, group in lines.items() if key != "water"),
        sum(len(group) for group in polygons.values()), sum(len(tile["rings"]) for tile in tiles), len(labels)))


if __name__ == "__main__":
    export(*sys.argv[1:])
