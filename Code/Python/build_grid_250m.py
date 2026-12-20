from __future__ import print_function

import json
import math
import os
import sys

import arcpy

from build_damage_indicator import MASK
from build_population_indicator import WORLDPOP


GRID = "Grid_250m"
CENTERS = "Grid_250m_Centers"
SIZE = 250.0
REFERENCE = arcpy.SpatialReference(32637)
BASE_FIELDS = ["CellID", "GridRow", "GridCol"]
AREA_FIELDS = ["CellArea_m2", "StudyArea_m2"]
AREA_TOL = 0.1


def study_mask():
    with arcpy.da.SearchCursor(MASK, ["SHAPE@"]) as rows:
        shapes = [row[0] for row in rows]
    result = shapes[0]
    for shape in shapes[1:]:
        result = result.union(shape)
    if result.area <= 0 or result.spatialReference.factoryCode != 32637:
        raise RuntimeError("Invalid study-area mask")
    return result


def rectangle(x, y, size):
    points = [(x, y), (x, y + size), (x + size, y + size), (x + size, y), (x, y)]
    return arcpy.Polygon(arcpy.Array([arcpy.Point(a, b) for a, b in points]), REFERENCE)


def origin():
    raster = arcpy.Raster(WORLDPOP)
    if (raster.spatialReference.factoryCode != 32637
            or abs(raster.meanCellWidth - 100.0) > 1e-7 or abs(raster.meanCellHeight - 100.0) > 1e-7):
        raise RuntimeError("Expected the aligned 100 m WorldPop raster")
    return raster.extent.XMin, raster.extent.YMin


def build(stage):
    mask = study_mask()
    x0, y0 = origin()
    bounds = mask.extent
    xmin = int(math.floor((bounds.XMin - x0) / SIZE))
    xmax = int(math.ceil((bounds.XMax - x0) / SIZE))
    ymin = int(math.floor((bounds.YMin - y0) / SIZE))
    ymax = int(math.ceil((bounds.YMax - y0) / SIZE))
    cells = []
    for row, j in enumerate(range(ymax - 1, ymin - 1, -1), 1):
        for col, i in enumerate(range(xmin, xmax), 1):
            x, y = x0 + i * SIZE, y0 + j * SIZE
            center = arcpy.PointGeometry(arcpy.Point(x + SIZE / 2, y + SIZE / 2), REFERENCE)
            if mask.disjoint(center):
                continue
            square = rectangle(x, y, SIZE)
            study_area = square.intersect(mask, 4).area
            if not (0 < study_area <= SIZE * SIZE + AREA_TOL):
                raise RuntimeError("Unexpected 250 m study-area intersection")
            cells.append(("G250_R%03d_C%03d" % (row, col), row, col,
                          square, center, study_area))
    if not cells:
        raise RuntimeError("250 m grid generation returned no cells")
    parent, name = os.path.split(stage)
    arcpy.CreateFileGDB_management(parent, name)
    for name, kind in ((GRID, "POLYGON"), (CENTERS, "POINT")):
        path = os.path.join(stage, name)
        arcpy.CreateFeatureclass_management(stage, name, kind, spatial_reference=REFERENCE)
        arcpy.AddField_management(path, "CellID", "TEXT", field_length=25)
        for field in BASE_FIELDS[1:]:
            arcpy.AddField_management(path, field, "LONG")
        if kind == "POLYGON":
            for field in AREA_FIELDS:
                arcpy.AddField_management(path, field, "DOUBLE")
            with arcpy.da.InsertCursor(path, BASE_FIELDS + AREA_FIELDS + ["SHAPE@"]) as rows:
                for cell_id, row, col, square, _, area in cells:
                    rows.insertRow((cell_id, row, col, SIZE * SIZE, area, square))
        else:
            with arcpy.da.InsertCursor(path, BASE_FIELDS + ["SHAPE@"]) as rows:
                for cell_id, row, col, _, center, _ in cells:
                    rows.insertRow((cell_id, row, col, center))
        arcpy.AddIndex_management(path, "CellID", "IdxCellID")
    verify(stage)


def verify(stage):
    grid = os.path.join(stage, GRID)
    centers = os.path.join(stage, CENTERS)
    x0, y0 = origin()
    mask = study_mask()
    for path in (grid, centers):
        if arcpy.Describe(path).spatialReference.factoryCode != 32637:
            raise RuntimeError("The 250 m grid coordinate system changed")
    center_by_id = {}
    with arcpy.da.SearchCursor(centers, BASE_FIELDS + ["SHAPE@"]) as rows:
        for cell_id, row, col, center in rows:
            if cell_id in center_by_id or mask.disjoint(center):
                raise RuntimeError("Duplicate or out-of-mask 250 m center")
            center_by_id[cell_id] = (row, col, center)
    ids = set()
    area_total = 0.0
    partial = 0
    with arcpy.da.SearchCursor(grid, BASE_FIELDS + AREA_FIELDS + ["SHAPE@"]) as rows:
        for cell_id, row, col, full, area, square in rows:
            center_row, center_col, center = center_by_id[cell_id]
            ext = square.extent
            if (cell_id in ids or (row, col) != (center_row, center_col)
                    or abs(ext.width - SIZE) > 0.001 or abs(ext.height - SIZE) > 0.001
                    or abs((ext.XMin - x0) / SIZE - round((ext.XMin - x0) / SIZE)) > 1e-5
                    or abs((ext.YMin - y0) / SIZE - round((ext.YMin - y0) / SIZE)) > 1e-5
                    or abs(full - square.area) > AREA_TOL
                    or abs(area - square.intersect(mask, 4).area) > AREA_TOL
                    or abs(center.firstPoint.X - (ext.XMin + SIZE / 2)) > 0.001
                    or abs(center.firstPoint.Y - (ext.YMin + SIZE / 2)) > 0.001):
                raise RuntimeError("Unexpected 250 m cell geometry or area: " + cell_id)
            ids.add(cell_id)
            area_total += area
            partial += int(area < full - AREA_TOL)
    if ids != set(center_by_id) or area_total > mask.area + AREA_TOL:
        raise RuntimeError("Unexpected 250 m grid coverage")
    print(json.dumps({"grid_250m_cells": len(ids), "partial_boundary_cells": partial,
                      "study_area_covered_km2": area_total / 1e6,
                      "study_mask_km2": mask.area / 1e6}, sort_keys=True))


if __name__ == "__main__":
    action, stage = sys.argv[1:]
    {"build": build, "verify": verify}[action](stage)
