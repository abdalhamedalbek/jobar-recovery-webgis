"""Export OSM markers and saved road destinations with ArcGIS Desktop Python."""
from __future__ import print_function

import argparse
import json
import os

import arcpy
import build_health_access_indicator as health


def export(gdb, output):
    def read(layer, fields):
        with arcpy.da.SearchCursor(os.path.join(gdb, layer), fields) as rows:
            return list(rows)

    previous = health.GDB
    try:
        health.GDB = gdb
        sites, duplicates = health.load_facilities()
    finally:
        health.GDB = previous

    # Match the WebGIS origin and its downward-positive Y axis.
    polygons = read("Study_Area_Mask_UTM37N", ["SHAPE@"])
    mask = polygons[0][0]
    for polygon, in polygons[1:]:
        mask = mask.union(polygon)
    extent = mask.extent
    points = []
    for source, layer in (("node", "Points"), ("area", "Areas")):
        for oid, kind, geom in read("OSM_Service_" + layer + "_UTM37N",
                                    ["osm_id", "fclass", "SHAPE@"]):
            key = "%s:%s" % (source, oid)
            if kind in health.HEALTH_TYPES and key not in sites:
                continue
            p = geom.firstPoint if source == "node" else geom.labelPoint
            points.append(dict(key=key, kind=kind, x=round(p.X - extent.XMin, 1),
                               y=round(extent.YMax - p.Y, 1)))
    nearest = {}
    for scale in ("100", "250"):
        for cell, key, distance in read("Grid_" + scale + "m_DmgPop_HealthAccess",
                                       ["CellID", "HealthOSM_ID", "HealthDist_m"]):
            if distance is None or distance < 0:
                continue
            if key not in sites:
                raise ValueError("Unknown health destination for " + cell)
            nearest[cell] = key

    payload = json.dumps(dict(points=points, nearest=nearest), sort_keys=True,
                         separators=(",", ":")).replace("<", "\\u003c")
    with open(output, "wb") as dest:
        dest.write(("window.JOBAR_SERVICES=" + payload + ";\n").encode("ascii"))
    print("Exported %d records and %d destinations. Skipped %d duplicate health areas."
          % (len(points), len(nearest), duplicates))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gdb", help="Path to Recovery_Working.gdb")
    parser.add_argument("output", help="Output services-data.js path")
    args = parser.parse_args()
    export(args.gdb, args.output)
