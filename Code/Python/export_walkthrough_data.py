from __future__ import print_function

import json
import os
import sys

import arcpy
import numpy


DAMAGE_CLASSES = ("Moderate Damage", "Severe Damage", "Destroyed")


def export(gdb, output):
    mask_source = os.path.join(gdb, "Study_Area_Mask_UTM37N")
    with arcpy.da.SearchCursor(mask_source, ["SHAPE@"]) as rows:
        mask = next(rows)[0]
        for geometry, in rows:
            mask = mask.union(geometry)
    extent = mask.extent

    def local_xy(x, y):
        return [round(x - extent.XMin, 1), round(extent.YMax - y, 1)]

    points_source = os.path.join(gdb, "Damage_Buildings_2016_UTM37N")
    if any(arcpy.Describe(source).spatialReference.factoryCode != 32637
           for source in (mask_source, points_source)):
        raise ValueError("The study mask and UNOSAT points must use WGS 84 / UTM zone 37N")

    points = [[] for _ in DAMAGE_CLASSES]
    with arcpy.da.SearchCursor(points_source, ["SHAPE@XY", "DmgCls"]) as rows:
        for xy, category in rows:
            points[DAMAGE_CLASSES.index(category)].append(local_xy(*xy))

    def read_raster(name):
        raster = arcpy.Raster(os.path.join(gdb, name))
        if (raster.spatialReference.factoryCode != 32637
                or raster.meanCellWidth != 100 or raster.meanCellHeight != 100):
            raise ValueError("Expected a 100 m raster in WGS 84 / UTM zone 37N for " + name)
        location = local_xy(raster.extent.XMin, raster.extent.YMax)
        return location, arcpy.RasterToNumPyArray(raster, nodata_to_value=255) if name.startswith("QC_") else (
            arcpy.RasterToNumPyArray(raster, nodata_to_value=-1))

    pop_origin, population = read_raster("WorldPop_2025_UTM100m")
    qc_origin, quality = read_raster("QC_NoData_WorldPop_2025_Masked")
    if any(abs((a - b) / 100.0 - round((a - b) / 100.0)) > 0.002
           for a, b in zip(pop_origin, qc_origin)):
        raise ValueError("The WorldPop raster and quality check must share the same 100 m alignment")
    if set(numpy.unique(quality)) - {0, 1, 255}:
        raise ValueError("Unexpected value in the WorldPop NoData check")

    payload = {
        "damagePoints": points,
        "population": {"origin": pop_origin, "rows": numpy.round(population.astype("float64"), 4).tolist()},
        "quality": {"origin": qc_origin, "rows": quality.tolist()},
    }
    with open(output, "wb") as destination:
        destination.write("window.JOBAR_WALKTHROUGH = ")
        destination.write(json.dumps(payload, separators=(",", ":"), allow_nan=False))
        destination.write(";\n")

    print("Exported %s UNOSAT points by class" % [len(group) for group in points])
    print("WorldPop rows and columns %s; origin %s" % (population.shape, pop_origin))
    print("Quality check: %d valid cells and %d missing cells" %
          (numpy.count_nonzero(quality == 0), numpy.count_nonzero(quality == 1)))


if __name__ == "__main__":
    export(*sys.argv[1:])
