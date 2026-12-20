from __future__ import print_function

import json
import math
import os
import sys

import arcpy
import numpy

from build_damage_indicator import GDB, MAP, PROJECT, VALUE_FIELDS


SOURCE_GRID = os.path.join(GDB, "Grid_100m_Damage_2016")
CENTERS = os.path.join(GDB, "Grid_100m_Centers")
WORLDPOP = os.path.join(GDB, "WorldPop_2025_UTM100m")
QC_RASTER = os.path.join(GDB, "QC_NoData_WorldPop_2025_Masked")
OUTPUT_NAME = "Grid_100m_Damage_Pop2025"
POP_FIELD = "Pop2025_Est"
NODATA_FIELD = "Pop2025_NoData"
FIELD_TOLERANCE_M = 0.002


def grid_records(path, includes_population=False):
    fields = ["CellID", "GridRow", "GridCol", "CellArea_m2", "StudyArea_m2", "SHAPE@WKB"] + VALUE_FIELDS
    if includes_population:
        fields.extend((POP_FIELD, NODATA_FIELD))
    records = {}
    with arcpy.da.SearchCursor(path, fields) as rows:
        for row in rows:
            if not row[0] or row[0] in records or not row[5]:
                raise RuntimeError("Missing or duplicated CellID or geometry")
            records[row[0]] = tuple(row[1:5]) + (str(row[5]),) + tuple(row[6:])
    return records


def pixels_for_centers(path, centers, nodata_code):
    raster = arcpy.Raster(path)
    if (raster.spatialReference.factoryCode != 32637 or raster.bandCount != 1
            or abs(raster.meanCellWidth - 100.0) > 1e-7 or abs(raster.meanCellHeight - 100.0) > 1e-7):
        raise RuntimeError("Expected a single 100 m UTM 37N raster: " + path)
    array = arcpy.RasterToNumPyArray(raster, nodata_to_value=nodata_code)
    if array.shape != (raster.height, raster.width):
        raise RuntimeError("Unexpected raster array dimensions: " + path)

    cells = {}
    max_offset = 0.0
    used_pixels = set()
    for cell_id, xy in centers.items():
        x, y = xy
        raster_col = int(round((x - raster.extent.XMin) / 100.0 - 0.5))
        raster_row = int(round((raster.extent.YMax - y) / 100.0 - 0.5))
        offset = max(abs(x - (raster.extent.XMin + (raster_col + 0.5) * 100.0)),
                     abs(y - (raster.extent.YMax - (raster_row + 0.5) * 100.0)))
        max_offset = max(max_offset, offset)
        if offset > FIELD_TOLERANCE_M:
            raise RuntimeError("Grid and raster are misaligned at %s: %s" % (cell_id, path))
        if not (0 <= raster_row < raster.height and 0 <= raster_col < raster.width):
            raise RuntimeError("Cell center is outside the raster extent: " + cell_id)
        pixel = (raster_row, raster_col)
        if pixel in used_pixels:
            raise RuntimeError("Grid centers map to the same pixel: " + cell_id)
        used_pixels.add(pixel)
        value = float(array[pixel])
        cells[cell_id] = None if value == nodata_code else value
    return cells, max_offset


def sample_population():
    grid = grid_records(SOURCE_GRID)
    if arcpy.Describe(SOURCE_GRID).spatialReference.factoryCode != 32637:
        raise RuntimeError("Unexpected coordinate system on the analysis grid")
    if arcpy.Describe(CENTERS).spatialReference.factoryCode != 32637:
        raise RuntimeError("Unexpected coordinate system on the grid centers")
    polygon_centers = {}
    with arcpy.da.SearchCursor(SOURCE_GRID, ["CellID", "SHAPE@XY"]) as rows:
        for cell_id, xy in rows:
            polygon_centers[cell_id] = xy
    centers = {}
    with arcpy.da.SearchCursor(CENTERS, ["CellID", "SHAPE@XY"]) as rows:
        for cell_id, xy in rows:
            if cell_id in centers or cell_id not in polygon_centers:
                raise RuntimeError("Unexpected grid center: " + cell_id)
            if max(abs(a - b) for a, b in zip(xy, polygon_centers[cell_id])) > FIELD_TOLERANCE_M:
                raise RuntimeError("The point does not match its polygon center: " + cell_id)
            centers[cell_id] = xy
    if set(centers) != set(grid):
        raise RuntimeError("The center points and grid polygons disagree")

    values, offset = pixels_for_centers(WORLDPOP, centers, -1)
    qc_values, _ = pixels_for_centers(QC_RASTER, centers, 255)
    for cell_id, population in values.items():
        qc_value = qc_values[cell_id]
        if qc_value != int(population is None):
            raise RuntimeError("WorldPop NoData differs from the 2025 QC raster at " + cell_id)
        if population is not None and (not numpy.isfinite(population) or population < 0):
            raise RuntimeError("Invalid population estimate at " + cell_id)

    good = sorted(cell_id for cell_id, value in values.items() if value is not None)
    missing = sorted(cell_id for cell_id, value in values.items() if value is None)
    probes = set([good[0], good[len(good) // 2], good[-1], max(good, key=values.get)] + missing[:2])
    for cell_id in probes:
        xy = centers[cell_id]
        independently_read = arcpy.GetCellValue_management(WORLDPOP, "%.8f %.8f" % xy, "1").getOutput(0)
        expected = values[cell_id]
        if expected is None:
            if independently_read.strip().lower() != "nodata":
                raise RuntimeError("Independent NoData sample failed at " + cell_id)
        elif abs(float(independently_read) - expected) > max(1e-5, expected * 1e-6):
            raise RuntimeError("Independent population sample failed at " + cell_id)

    print(json.dumps({
        "total_cells": len(values),
        "valid_cells": len(good),
        "nodata_cells": len(missing),
        "valid_zero_cells": sum(values[cell_id] == 0.0 for cell_id in good),
        "max_population_estimate": max(values[cell_id] for cell_id in good),
        "mean_in_valid_cells": math.fsum(values[cell_id] for cell_id in good) / len(good),
        "max_center_offset_m": offset,
        "example": {"cell_id": max(good, key=values.get), "estimate": max(values[cell_id] for cell_id in good)},
        "confirmed_by_qc_cells": len(values),
        "independent_probes": len(probes),
    }, sort_keys=True))
    return values


def validate(path):
    source = grid_records(SOURCE_GRID)
    output = grid_records(path, includes_population=True)
    if set(source) != set(output):
        raise RuntimeError("The population output is missing grid cells")
    if any(output[cell_id][:-2] != source[cell_id] for cell_id in source):
        raise RuntimeError("The population output changed the existing damage grid")
    if arcpy.Describe(path).spatialReference.factoryCode != 32637:
        raise RuntimeError("Unexpected population output coordinate system")
    population_values = {}
    for cell_id, row in output.items():
        estimate, missing = row[-2:]
        if missing != int(estimate is None):
            raise RuntimeError("Missing-value flag differs from population estimate at " + cell_id)
        population_values[cell_id] = estimate
    return population_values


def build(stage):
    values = sample_population()
    folder, gdb = os.path.split(stage)
    arcpy.CreateFileGDB_management(folder, gdb)
    output = os.path.join(stage, OUTPUT_NAME)
    arcpy.Copy_management(SOURCE_GRID, output)
    arcpy.AddField_management(output, POP_FIELD, "DOUBLE",
                              field_alias="WorldPop 2025 estimated people per cell")
    arcpy.AddField_management(output, NODATA_FIELD, "SHORT",
                              field_alias="WorldPop 2025 NoData flag (1 = missing)")
    with arcpy.da.UpdateCursor(output, ["CellID", POP_FIELD, NODATA_FIELD]) as rows:
        for row in rows:
            estimate = values[row[0]]
            rows.updateRow((row[0], estimate, int(estimate is None)))
    if validate(output) != values:
        raise RuntimeError("Saved population estimates differ from raster samples")
    print("Verified staged result: " + output)


def publish(stage):
    staged = os.path.join(stage, OUTPUT_NAME)
    expected = validate(staged)
    target = os.path.join(GDB, OUTPUT_NAME)
    if not arcpy.Exists(target):
        arcpy.Copy_management(staged, target)
    if validate(target) != expected:
        raise RuntimeError("Project output differs from the validated population indicator")
    print("Verified project output: " + target)


def verify_map(stage):
    os.chdir(PROJECT)
    target = os.path.join(GDB, OUTPUT_NAME)
    if validate(target) != validate(os.path.join(stage, OUTPUT_NAME)):
        raise RuntimeError("Project output differs from the verified population indicator")
    document = arcpy.mapping.MapDocument(MAP)
    roots = arcpy.mapping.ListLayers(document)
    expected = os.path.normcase(os.path.normpath(target))
    match = [layer for layer in roots
             if layer.supports("DATASOURCE") and not layer.isBroken
             and os.path.normcase(os.path.normpath(layer.dataSource)) == expected]
    if len(match) != 1 or not match[0].longName.startswith("02_Study_Area_Clipped_Data\\"):
        raise RuntimeError("Expected one population layer in the study-area group")
    print("Verified in map: " + match[0].longName)


if __name__ == "__main__":
    action, stage = sys.argv[1:]
    {"build": build, "publish": publish, "verify_map": verify_map}[action](stage)
