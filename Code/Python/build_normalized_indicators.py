from __future__ import print_function

import json
import math
import os
import sys
from collections import Counter

import arcpy

from build_damage_indicator import GDB, MAP, PROJECT
from build_health_access_indicator import OUTPUT as HEALTH_GRID, validate as health_records
from build_population_indicator import grid_records


INPUT = os.path.join(GDB, HEALTH_GRID)
OUTPUT = "Grid_100m_Indicators_Normalized"
REFERENCE = "Norm_100m_Reference"
READY = "MCDA_Ready"
CRITERIA = (
    ("Dmg_Total", "Damage_Norm", "More recorded building damage"),
    ("Pop2025_Est", "Pop2025_Norm", "More estimated residents"),
    ("HealthDist_m", "HealthGap_Norm", "Greater distance to a mapped health facility"),
)
FIELDS = [criterion[1] for criterion in CRITERIA]
REFERENCE_FIELDS = (
    ("InputField", "TEXT", 24),
    ("NormField", "TEXT", 24),
    ("MinObserved", "DOUBLE", None),
    ("MaxObserved", "DOUBLE", None),
    ("NValid", "LONG", None),
    ("NMissing", "LONG", None),
    ("HighMeans", "TEXT", 96),
    ("ScaleMethod", "TEXT", 30),
    ("MissingRule", "TEXT", 40),
)
REFERENCE_NAMES = [item[0] for item in REFERENCE_FIELDS]


def inputs_and_scale(input_grid=INPUT):
    inputs = {}
    with arcpy.da.SearchCursor(input_grid, ["CellID"] + [item[0] for item in CRITERIA]) as rows:
        for row in rows:
            cell_id = row[0]
            if not cell_id or cell_id in inputs:
                raise RuntimeError("Missing or repeated CellID")
            inputs[cell_id] = tuple(row[1:])

    reference = {}
    for i, (input_field, normalized_field, high_means) in enumerate(CRITERIA):
        valid = [row[i] for row in inputs.values() if row[i] is not None]
        if not valid or any(math.isinf(v) or math.isnan(v) or v < 0 for v in valid):
            raise RuntimeError("Invalid source values for " + input_field)
        floor, ceiling = float(min(valid)), float(max(valid))
        if ceiling <= floor:
            raise RuntimeError("The input has no usable range: " + input_field)
        reference[normalized_field] = (
            input_field, normalized_field, floor, ceiling, len(valid), len(inputs) - len(valid),
            high_means, "Observed min-max, 0 to 1", "Keep NULL and flag incomplete cells",
        )
    return inputs, reference


def normalized_rows(inputs, reference):
    ranges = [reference[name][2:4] for name in FIELDS]
    output = {}
    for cell_id, values in inputs.items():
        scaled = tuple(None if value is None else (value - floor) / (ceiling - floor)
                       for value, (floor, ceiling) in zip(values, ranges))
        output[cell_id] = scaled + (int(None not in scaled),)
    return output


def validate(grid, table, expected, reference):
    if arcpy.Describe(grid).spatialReference.factoryCode != 32637:
        raise RuntimeError("Unexpected coordinate system in normalized grid")
    if grid_records(grid, includes_population=True) != grid_records(INPUT, includes_population=True):
        raise RuntimeError("Damage, population, or grid geometry changed")
    if health_records(grid) != health_records(INPUT):
        raise RuntimeError("Health access values changed")
    with arcpy.da.SearchCursor(grid, ["CellID"] + FIELDS + [READY]) as rows:
        observed = {row[0]: row[1:] for row in rows}
    if observed != expected:
        raise RuntimeError("Saved normalized values or completeness flags differ")
    for i in range(len(FIELDS)):
        valid = [row[i] for row in observed.values() if row[i] is not None]
        if min(valid) != 0.0 or max(valid) != 1.0:
            raise RuntimeError("The saved normalized criterion does not span 0 to 1")
    with arcpy.da.SearchCursor(table, REFERENCE_NAMES) as rows:
        stored = {row[1]: tuple(row) for row in rows}
    if stored != reference or int(arcpy.GetCount_management(table).getOutput(0)) != len(CRITERIA):
        raise RuntimeError("The saved reference table differs from the normalization used")


def build(stage):
    source, reference = inputs_and_scale()
    expected = normalized_rows(source, reference)
    folder, gdb_name = os.path.split(stage)
    arcpy.CreateFileGDB_management(folder, gdb_name)
    output = os.path.join(stage, OUTPUT)
    arcpy.Copy_management(INPUT, output)
    for _, name, high_means in CRITERIA:
        arcpy.AddField_management(output, name, "DOUBLE", field_alias=high_means + " (0 to 1)")
    arcpy.AddField_management(output, READY, "SHORT",
                              field_alias="All three criteria available (1 = yes)")
    with arcpy.da.UpdateCursor(output, ["CellID"] + FIELDS + [READY]) as rows:
        for row in rows:
            rows.updateRow((row[0],) + expected[row[0]])

    arcpy.CreateTable_management(stage, REFERENCE)
    table = os.path.join(stage, REFERENCE)
    for name, field_type, length in REFERENCE_FIELDS:
        options = {"field_length": length} if length else {}
        arcpy.AddField_management(table, name, field_type, **options)
    with arcpy.da.InsertCursor(table, REFERENCE_NAMES) as rows:
        for name in FIELDS:
            rows.insertRow(reference[name])
    validate(output, table, expected, reference)
    missing = Counter((row[1] is None, row[2] is None) for row in expected.values())
    print(json.dumps({
        "cells": len(expected),
        "complete_cells": missing[(False, False)],
        "population_only_missing": missing[(True, False)],
        "access_only_missing": missing[(False, True)],
        "both_missing": missing[(True, True)],
        "ranges": [reference[name][:6] for name in FIELDS],
    }, sort_keys=True))


def check_project():
    source, reference = inputs_and_scale()
    grid = os.path.join(GDB, OUTPUT)
    table = os.path.join(GDB, REFERENCE)
    validate(grid, table, normalized_rows(source, reference), reference)
    return grid


def publish(stage):
    for name in (OUTPUT, REFERENCE):
        target = os.path.join(GDB, name)
        if not arcpy.Exists(target):
            arcpy.Copy_management(os.path.join(stage, name), target)
    grid = check_project()
    print("Verified project result: " + grid)
    add_to_map(grid)


def path_key(path):
    return os.path.normcase(os.path.normpath(path))


def local_layers(document, frame):
    layers = arcpy.mapping.ListLayers(document, "", frame)
    for layer in layers:
        if layer.isGroupLayer:
            continue
        if layer.isBroken or not path_key(layer.dataSource).startswith(path_key(PROJECT) + os.sep):
            raise RuntimeError("Unexpected data source for %s: %s" % (layer.longName, layer.dataSource))
    return layers


def add_to_map(grid):
    os.chdir(PROJECT)
    document = arcpy.mapping.MapDocument(MAP)
    frame, = arcpy.mapping.ListDataFrames(document)
    layers = local_layers(document, frame)
    group, = [layer for layer in layers
              if layer.isGroupLayer and layer.longName == "02_Study_Area_Clipped_Data"]
    if any(layer.supports("DATASOURCE") and path_key(layer.dataSource) == path_key(grid)
           for layer in layers):
        return
    result_layer = arcpy.mapping.Layer(grid)
    result_layer.visible = False
    arcpy.mapping.AddLayerToGroup(frame, group, result_layer, "TOP")
    document.save()


def verify_map():
    grid = os.path.join(GDB, OUTPUT)
    document = arcpy.mapping.MapDocument(MAP)
    frame, = arcpy.mapping.ListDataFrames(document)
    matching = [layer for layer in local_layers(document, frame)
                if layer.supports("DATASOURCE") and not layer.isBroken
                and path_key(layer.dataSource) == path_key(grid)]
    if len(matching) != 1 or not matching[0].longName.startswith("02_Study_Area_Clipped_Data\\"):
        raise RuntimeError("Expected one normalized indicator layer in the study-area group")
    print("Verified in map: " + matching[0].longName)


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "verify_map":
        verify_map()
    elif action == "verify_data":
        print("Verified normalized values and reference table: " + check_project())
    else:
        {"build": build, "publish": publish}[action](sys.argv[2])
