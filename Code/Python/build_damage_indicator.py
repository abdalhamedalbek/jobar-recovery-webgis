from __future__ import print_function

import json
import os
import sys
from collections import Counter, defaultdict

import arcpy


PROJECT = os.environ.get("JOBAR_PROJECT_DIR") or os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "ArcMap"))
GDB = os.path.join(PROJECT, "Recovery_Working.gdb")
MAP = os.path.join(PROJECT, "Recovery_Analysis_Working.mxd")
GRID = os.path.join(GDB, "Grid_100m")
DAMAGE = os.path.join(GDB, "Damage_Buildings_2016_UTM37N")
MASK = os.path.join(GDB, "Study_Area_Mask_UTM37N")
OUTPUT = "Grid_100m_Damage_2016"
CLASSES = (("Destroyed", "Dmg_Destroyed", "Destroyed buildings"),
           ("Severe Damage", "Dmg_Severe", "Severely damaged buildings"),
           ("Moderate Damage", "Dmg_Moderate", "Moderately damaged buildings"))
TOTAL_FIELD = "Dmg_Total"
VALUE_FIELDS = [field for _, field, _ in CLASSES] + [TOTAL_FIELD]


def checked_grid(path):
    records = {}
    with arcpy.da.SearchCursor(path, ["OID@", "CellID", "SHAPE@WKB"]) as rows:
        for oid, cell_id, shape in rows:
            if not cell_id or not shape:
                raise RuntimeError("Missing grid identifier or geometry")
            records[oid] = (cell_id, str(shape))
    if len(records) != len(set(cell_id for cell_id, _ in records.values())):
        raise RuntimeError("Grid cell identifiers must be unique")
    return records


def validate(path):
    grid = {cell_id: shape for cell_id, shape in checked_grid(GRID).values()}
    output = {cell_id: shape for cell_id, shape in checked_grid(path).values()}
    if output != grid:
        raise RuntimeError("Some grid cells or geometries changed")
    if arcpy.Describe(path).spatialReference.factoryCode != 32637:
        raise RuntimeError("Unexpected result coordinate system")
    totals = Counter()
    counts_by_cell = {}
    with arcpy.da.SearchCursor(path, ["CellID"] + VALUE_FIELDS) as rows:
        for row in rows:
            cell_id, values = row[0], row[1:]
            if any(value is None or value < 0 for value in values) or values[-1] != sum(values[:-1]):
                raise RuntimeError("Invalid counts for " + cell_id)
            counts_by_cell[cell_id] = values
            for field, value in zip(VALUE_FIELDS, values):
                totals[field] += value
    return totals, counts_by_cell


def build(stage):
    folder, gdb_name = os.path.split(stage)
    arcpy.CreateFileGDB_management(folder, gdb_name)
    arcpy.env.workspace = stage
    arcpy.env.scratchWorkspace = stage
    arcpy.env.overwriteOutput = False
    for path in (GRID, DAMAGE, MASK):
        if arcpy.Describe(path).spatialReference.factoryCode != 32637:
            raise RuntimeError("Expected UTM zone 37N for " + path)
    grid = checked_grid(GRID)
    severity_by_oid = {}
    class_names = set(category for category, _, _ in CLASSES)
    with arcpy.da.SearchCursor(DAMAGE, ["OID@", "GrpDmgCls", "DmgCls"]) as rows:
        for oid, group, severity in rows:
            if group != "Damaged Buildings" or severity not in class_names:
                raise RuntimeError("Unrecognized building damage record: %s, %s" % (group, severity))
            severity_by_oid[oid] = severity

    join_output = os.path.join(stage, "Damage_Grid_Join")
    arcpy.SpatialJoin_analysis(DAMAGE, GRID, join_output, "JOIN_ONE_TO_MANY", "KEEP_ALL",
                               match_option="INTERSECT")
    matches = defaultdict(set)
    seen = set()
    with arcpy.da.SearchCursor(join_output, ["TARGET_FID", "JOIN_FID"]) as rows:
        for point_oid, grid_oid in rows:
            seen.add(point_oid)
            if grid_oid != -1:
                matches[point_oid].add(grid[grid_oid][0])
    if seen != set(severity_by_oid):
        raise RuntimeError("Spatial Join did not account for every damage record")

    counts = defaultdict(Counter)
    for point_oid, cell_ids in matches.items():
        # A point on a shared edge belongs to the first CellID in sort order.
        counts[min(cell_ids)][severity_by_oid[point_oid]] += 1

    unmatched = set(severity_by_oid).difference(matches)
    mask_polygons = [row[0] for row in arcpy.da.SearchCursor(MASK, ["SHAPE@"])]
    outside_mask = 0
    if unmatched:
        with arcpy.da.SearchCursor(DAMAGE, ["OID@", "SHAPE@"]) as rows:
            for oid, point in rows:
                if oid in unmatched and all(area.disjoint(point) for area in mask_polygons):
                    outside_mask += 1

    output = os.path.join(stage, OUTPUT)
    arcpy.Copy_management(GRID, output)
    for _, field, alias in CLASSES:
        arcpy.AddField_management(output, field, "LONG", field_alias=alias)
    arcpy.AddField_management(output, TOTAL_FIELD, "LONG",
                              field_alias="Total recorded building damage")
    with arcpy.da.UpdateCursor(output, ["CellID"] + VALUE_FIELDS) as rows:
        for row in rows:
            class_values = [counts[row[0]][category] for category, _, _ in CLASSES]
            rows.updateRow([row[0]] + class_values + [sum(class_values)])

    totals, output_cells = validate(output)
    by_class_input = Counter(severity_by_oid.values())
    by_class_unmatched = Counter(severity_by_oid[oid] for oid in unmatched)
    for category, field, _ in CLASSES:
        if by_class_input[category] != totals[field] + by_class_unmatched[category]:
            raise RuntimeError("The totals do not reconcile for " + category)
    if totals[TOTAL_FIELD] + len(unmatched) != len(severity_by_oid):
        raise RuntimeError("Input and output totals did not reconcile")
    summary = {
        "input_records": len(severity_by_oid),
        "input_by_class": by_class_input,
        "matched_records": totals[TOTAL_FIELD],
        "allocated_by_field": totals,
        "unmatched_records": len(unmatched),
        "unmatched_by_class": by_class_unmatched,
        "unmatched_outside_mask": outside_mask,
        "unmatched_inside_mask": len(unmatched) - outside_mask,
        "shared_edge_records": sum(len(cell_ids) > 1 for cell_ids in matches.values()),
        "grid_cells": len(output_cells),
        "cells_with_recorded_damage": sum(values[-1] > 0 for values in output_cells.values()),
        "maximum_records_per_cell": max(values[-1] for values in output_cells.values()),
    }
    print(json.dumps(summary, sort_keys=True))


def publish(stage):
    source = os.path.join(stage, OUTPUT)
    target = os.path.join(GDB, OUTPUT)
    expected = validate(source)
    if not arcpy.Exists(target):
        arcpy.Copy_management(source, target)
    if validate(target) != expected:
        raise RuntimeError("The project dataset differs from the validated result")
    print("Verified project output: " + target)


def verify_map(stage):
    target = os.path.join(GDB, OUTPUT)
    if validate(target) != validate(os.path.join(stage, OUTPUT)):
        raise RuntimeError("The saved project counts differ from the validated result")
    document = arcpy.mapping.MapDocument(MAP)
    def existing_path(path):
        return os.path.normcase(os.path.normpath(path))

    layers = arcpy.mapping.ListLayers(document)
    for layer in layers:
        if layer.isGroupLayer:
            continue
        if layer.isBroken or not existing_path(layer.dataSource).startswith(existing_path(PROJECT) + os.sep):
            raise RuntimeError("Unexpected source in the saved project: " + layer.longName)
    matching = [layer for layer in layers
                if not layer.isGroupLayer and layer.supports("DATASOURCE")
                and existing_path(layer.dataSource) == existing_path(target)]
    if len(matching) != 1 or matching[0].isBroken:
        for candidate in layers:
            if "Grid_100m" in candidate.name:
                print(candidate.name, candidate.dataSource, candidate.isBroken)
        raise RuntimeError("Expected one working damage indicator layer in ArcMap")
    layer = matching[0]
    if not layer.longName.startswith("02_Study_Area_Clipped_Data\\"):
        raise RuntimeError("The damage indicator is outside the study-area group")
    if layer.symbologyType != "GRADUATED_COLORS" or layer.symbology.valueField != TOTAL_FIELD:
        raise RuntimeError("The map does not display the damage totals")
    print("Verified in map: " + layer.longName)
    print("Saved color breaks: " + str(layer.symbology.classBreakValues))
    print("Saved class labels: " + str(layer.symbology.classBreakLabels))


if __name__ == "__main__":
    action, stage = sys.argv[1:]
    {"build": build, "publish": publish, "verify_map": verify_map}[action](stage)
